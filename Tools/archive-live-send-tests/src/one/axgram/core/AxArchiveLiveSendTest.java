package one.axgram.core;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.MessageObject;
import org.telegram.messenger.NotificationCenter;
import org.telegram.messenger.SendMessagesHelper;
import org.telegram.messenger.UserConfig;
import org.telegram.tgnet.TLRPC;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AxArchiveLiveSendTest {
    @Test public void savedCopiesOfTwoVoicesAndOneRoundAreAccepted() throws Exception {
        assertEquals("YES", InstrumentationRegistry.getArguments().getString("confirmArchiveCopiesToSaved"));
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        assertEquals("one.axgram.android.stage1", instrumentation.getTargetContext().getPackageName());
        instrumentation.runOnMainSync(ApplicationLoader::postInitApplication);
        int account = UserConfig.selectedAccount;
        long owner = UserConfig.getInstance(account).getClientUserId();
        assertTrue("Signed-in test account required", owner > 0);
        ArrayList<MessageObject> selected = new ArrayList<>();
        int voices = 0, rounds = 0;
        for (AxDeletedMessages.Entry entry : AxDeletedMessages.getInstance().getAllEntries(account)) {
            if (entry.dialogId != owner) continue;
            MessageObject message = new MessageObject(account, entry.message, false, true);
            boolean eligible = message.isVoice() && voices < 2 || message.isRoundVideo() && rounds < 1;
            if (!eligible) continue;
            java.io.File file = AxDeletedMessages.getMediaFile(account, message.messageOwner);
            if (file == null || !file.isFile()) continue;
            message.axDeleted = true;
            selected.add(message);
            if (message.isVoice()) voices++; else rounds++;
            if (voices == 2 && rounds == 1) break;
        }
        assertEquals("Two saved voice fixtures required; nothing sent yet", 2, voices);
        assertEquals("One saved round fixture required; nothing sent yet", 1, rounds);
        CountDownLatch completed = new CountDownLatch(3);
        HashSet<Integer> received = new HashSet<>();
        HashSet<Integer> localIds = new HashSet<>();
        ArrayList<String> errors = new ArrayList<>();
        int[] accepted = new int[2];
        NotificationCenter.NotificationCenterDelegate listener = (id, a, args) -> {
            if (id == NotificationCenter.didReceiveNewMessages) {
                if (args.length > 1 && ((Number) args[0]).longValue() == owner && args[1] instanceof ArrayList) {
                    for (Object value : (ArrayList<?>) args[1]) {
                        if (!(value instanceof MessageObject)) continue;
                        MessageObject local = (MessageObject) value;
                        if (local.messageOwner.params != null && local.messageOwner.params.containsKey("axArchiveCopy")) {
                            localIds.add(local.getId());
                        }
                    }
                }
                return;
            }
            if (id == NotificationCenter.messageSendError) {
                if (args.length > 0 && localIds.contains(((Number) args[0]).intValue())) errors.add("send error");
                return;
            }
            if (args.length < 4 || !(args[2] instanceof TLRPC.Message)) return;
            TLRPC.Message message = (TLRPC.Message) args[2];
            boolean ours = localIds.contains(((Number) args[0]).intValue())
                    || message.params != null && message.params.containsKey("axArchiveCopy");
            if (((Number) args[3]).longValue() != owner || !ours || !received.add(message.id)) return;
            if (message.media == null || message.media.document == null || message.media.document.access_hash == 0) {
                errors.add("No server document");
            } else if (MessageObject.isVoiceMessage(message)) {
                accepted[0]++;
            } else if (MessageObject.isRoundVideoMessage(message)) {
                accepted[1]++;
            } else {
                errors.add("Wrong media type");
            }
            completed.countDown();
        };
        instrumentation.runOnMainSync(() -> {
            NotificationCenter.getInstance(account).addObserver(listener, NotificationCenter.didReceiveNewMessages);
            NotificationCenter.getInstance(account).addObserver(listener, NotificationCenter.messageReceivedByServer);
            NotificationCenter.getInstance(account).addObserver(listener, NotificationCenter.messageSendError);
        });
        try {
            instrumentation.runOnMainSync(() -> SendMessagesHelper.getInstance(account)
                    .sendMessage(selected, owner, false, false, true, 0, 0));
            assertTrue("Server confirmations timed out: " + errors, completed.await(90, TimeUnit.SECONDS));
            assertTrue("Send errors: " + errors, errors.isEmpty());
            assertEquals(2, accepted[0]);
            assertEquals(1, accepted[1]);
        } finally {
            instrumentation.runOnMainSync(() -> {
                NotificationCenter.getInstance(account).removeObserver(listener, NotificationCenter.didReceiveNewMessages);
                NotificationCenter.getInstance(account).removeObserver(listener, NotificationCenter.messageReceivedByServer);
                NotificationCenter.getInstance(account).removeObserver(listener, NotificationCenter.messageSendError);
            });
        }
    }
}
