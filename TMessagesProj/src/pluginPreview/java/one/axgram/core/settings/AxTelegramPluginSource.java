package one.axgram.core.settings;

import android.net.Uri;

import java.io.File;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.Locale;

import org.telegram.messenger.AccountInstance;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ChatObject;
import org.telegram.messenger.FileLoader;
import org.telegram.messenger.MessageObject;
import org.telegram.messenger.NotificationCenter;
import org.telegram.tgnet.TLRPC;

final class AxTelegramPluginSource implements NotificationCenter.NotificationCenterDelegate {
    private static final int HISTORY_PAGE_SIZE = 100;
    private static final int MAX_PLUGINS = 32;
    private static final long MAX_PLUGIN_BYTES = 2_000_000;
    private static final long MAX_SCAN_BYTES = 12_000_000;
    private final int account;
    private final AccountInstance instance;
    private final LinkedHashMap<String, Candidate> pending = new LinkedHashMap<>();
    private final ArrayList<Candidate> completed = new ArrayList<>();
    private final Runnable timeout = this::finish;
    private Callback callback;
    private String username;
    private String title;
    private int requestId;
    private int nextOffset;
    private boolean observing;

    static final class Candidate {
        final String name;
        final long size;
        final long date;
        final int post;
        File file;

        Candidate(TLRPC.Document document, TLRPC.Message message) {
            name = FileLoader.getDocumentFileName(document);
            size = document.size;
            post = message.id;
            date = Math.max(message.date, message.edit_date);
        }
    }

    interface Callback {
        void done(String username, String title, ArrayList<Candidate> files, int missing, int nextOffset);
    }

    AxTelegramPluginSource(int account) {
        this.account = account;
        instance = AccountInstance.getInstance(account);
    }

    static String parseUsername(String input) {
        String value = input.trim();
        if (value.startsWith("@")) {
            value = value.substring(1);
        } else if (value.contains("/") || value.contains(":")) {
            Uri uri = Uri.parse(value.startsWith("t.me/") ? "https://" + value : value);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || !"t.me".equalsIgnoreCase(uri.getHost())
                    || uri.getUserInfo() != null || uri.getPort() != -1 || uri.getPathSegments().size() != 1) {
                return null;
            }
            value = uri.getPathSegments().get(0);
        }
        return value.matches("[A-Za-z][A-Za-z0-9_]{3,31}") ? value.toLowerCase(Locale.ROOT) : null;
    }

    void load(String username, int offset, Callback callback) {
        cancel();
        this.callback = callback;
        this.username = username;
        AndroidUtilities.runOnUIThread(timeout, 25_000);
        instance.getMessagesController().getUserNameResolver().resolve(username, peerId -> {
            if (this.callback != callback) return;
            TLRPC.Chat chat = peerId != null && peerId < 0 ? instance.getMessagesController().getChat(-peerId) : null;
            if (chat == null || !ChatObject.isChannelAndNotMegaGroup(chat)
                    || ChatObject.getPublicUsername(chat) == null || ChatObject.getPublicUsername(chat).isEmpty()) {
                finish();
                return;
            }
            title = chat.title;
            TLRPC.TL_messages_getHistory request = new TLRPC.TL_messages_getHistory();
            request.peer = instance.getMessagesController().getInputPeer(peerId);
            request.limit = HISTORY_PAGE_SIZE;
            request.offset_id = offset;
            requestId = instance.getConnectionsManager().sendRequest(request, (response, error) ->
                    AndroidUtilities.runOnUIThread(() -> {
                        if (this.callback != callback) return;
                        requestId = 0;
                        if (response instanceof TLRPC.messages_Messages) {
                            TLRPC.messages_Messages page = (TLRPC.messages_Messages) response;
                            loadFiles(page.messages, offset);
                        } else {
                            title = null;
                            finish();
                        }
                    }));
        });
    }

    private void loadFiles(ArrayList<TLRPC.Message> messages, int offset) {
        FileLoader loader = instance.getFileLoader();
        NotificationCenter notifications = instance.getNotificationCenter();
        notifications.addObserver(this, NotificationCenter.fileLoaded);
        notifications.addObserver(this, NotificationCenter.fileLoadFailed);
        observing = true;
        long totalBytes = 0;
        int count = 0;
        HashSet<String> seen = new HashSet<>();
        int cursor = offset;
        messages.sort((a, b) -> Integer.compare(b.id, a.id));
        for (TLRPC.Message message : messages) {
            if (message.id <= 0 || (cursor != 0 && message.id >= cursor)) continue;
            int previous = cursor;
            cursor = message.id;
            TLRPC.MessageMedia media = MessageObject.getMedia(message);
            TLRPC.Document document = media == null ? null : media.document;
            if (document == null || !FileLoader.getDocumentFileName(document)
                    .trim().toLowerCase(Locale.ROOT).matches(".*[.](plugin|elyx|eaf)")) continue;
            if (document.size <= 0 || document.size > MAX_PLUGIN_BYTES) {
                completed.add(new Candidate(document, message));
                continue;
            }
            if (count >= MAX_PLUGINS || totalBytes + document.size > MAX_SCAN_BYTES) {
                cursor = previous;
                break;
            }
            String key = FileLoader.getAttachFileName(document);
            if (!seen.add(key)) continue;
            Candidate candidate = new Candidate(document, message);
            count++;
            totalBytes += document.size;
            File cached = loader.getPathToAttach(document, true);
            if (cached.isFile() && cached.length() == candidate.size) {
                candidate.file = cached;
                completed.add(candidate);
            } else {
                pending.put(key, candidate);
                loader.loadFile(document, new MessageObject(account, message, false, false), FileLoader.PRIORITY_NORMAL, 1);
            }
        }
        if (cursor != offset) {
            nextOffset = cursor;
        }
        if (pending.isEmpty()) finish();
        else {
            AndroidUtilities.cancelRunOnUIThread(timeout);
            AndroidUtilities.runOnUIThread(timeout, 45_000);
        }
    }

    @Override
    public void didReceivedNotification(int event, int account, Object... args) {
        if (account != this.account || args.length == 0) return;
        Candidate candidate = pending.remove(args[0]);
        if (candidate == null) return;
        if (event == NotificationCenter.fileLoaded && args.length > 1 && args[1] instanceof File) {
            File file = (File) args[1];
            if (file.isFile() && file.length() == candidate.size) {
                candidate.file = file;
            }
        }
        completed.add(candidate);
        if (pending.isEmpty()) finish();
        else {
            AndroidUtilities.cancelRunOnUIThread(timeout);
            AndroidUtilities.runOnUIThread(timeout, 45_000);
        }
    }

    private void finish() {
        if (callback == null) return;
        Callback result = callback;
        String channel = username;
        String name = requestId == 0 ? title : null;
        ArrayList<Candidate> files = new ArrayList<>(completed);
        files.addAll(pending.values());
        int failed = 0;
        int next = nextOffset;
        cancel();
        result.done(channel, name, files, failed, next);
    }

    void cancel() {
        callback = null;
        AndroidUtilities.cancelRunOnUIThread(timeout);
        if (requestId != 0) {
            instance.getConnectionsManager().cancelRequest(requestId, true);
            requestId = 0;
        }
        if (observing) {
            instance.getNotificationCenter().removeObserver(this, NotificationCenter.fileLoaded);
            instance.getNotificationCenter().removeObserver(this, NotificationCenter.fileLoadFailed);
            observing = false;
        }
        pending.clear();
        completed.clear();
        title = null;
        nextOffset = 0;
    }
}
