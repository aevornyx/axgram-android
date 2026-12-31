package com.exteragram.messenger.utils;

import androidx.annotation.Keep;

import org.telegram.messenger.FileLoader;
import org.telegram.messenger.MessageObject;

import java.io.File;

@Keep
public final class ChatUtils {
    private static final ChatUtils INSTANCE = new ChatUtils();

    private ChatUtils() {}

    public static ChatUtils getInstance() {
        return INSTANCE;
    }

    public String getPathToMessage(MessageObject message) {
        if (message == null || message.messageOwner == null) return null;
        String attachment = message.messageOwner.attachPath;
        if (attachment != null && !attachment.isEmpty() && new File(attachment).isFile()) return attachment;
        File file = FileLoader.getInstance(message.currentAccount).getPathToMessage(message.messageOwner);
        return file != null && file.isFile() ? file.getAbsolutePath() : null;
    }
}
