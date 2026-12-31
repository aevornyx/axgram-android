package one.axgram.core;

import android.content.Context;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.telegram.tgnet.TLRPC;

import java.util.ArrayList;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

@RunWith(AndroidJUnit4.class)
public class AxHistoryDeviceTest {
    private Context context;
    private AxMessageHistory history;

    @Before
    public void setUp() {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        assertEquals("one.axgram.android.stage1", context.getPackageName());
        AxArchiveTestRunner.requireEmptyProfile(context);
        context.deleteDatabase("axgram_edits.db");
        history = new AxMessageHistory(context);
    }

    @After
    public void tearDown() {
        if (history != null) history.close();
        if (context != null && "one.axgram.android.stage1".equals(context.getPackageName())) {
            AxArchiveTestRunner.requireEmptyProfile(context);
            context.deleteDatabase("axgram_edits.db");
        }
    }

    @Test
    public void realSqliteVersionsSurviveReopenAndAccountIsolation() {
        history.record(1001, -55, message("Original", 0), message("Edited", 200));
        history.record(1001, -55, message("Original", 0), message("Edited", 200));
        history.record(1001, -55, message("Edited", 200), message("Original", 200));
        history.close();
        history = new AxMessageHistory(context);
        ArrayList<AxMessageHistory.Version> versions = history.getVersions(1001, -55, 7, Long.MAX_VALUE);
        assertEquals(3, versions.size());
        assertEquals("Original", versions.get(0).message.message);
        assertEquals("Edited", versions.get(1).message.message);
        assertTrue(history.getVersions(2002, -55, 7, Long.MAX_VALUE).isEmpty());
        history.clear(2002, -55, 7);
        assertEquals(3, history.getVersions(1001, -55, 7, Long.MAX_VALUE).size());
        history.clear(1001, -55, 7);
        assertTrue(history.getVersions(1001, -55, 7, Long.MAX_VALUE).isEmpty());
    }

    private static TLRPC.Message message(String text, int editDate) {
        TLRPC.TL_message message = new TLRPC.TL_message();
        message.id = 7;
        message.date = 100;
        message.edit_date = editDate;
        if (editDate > 0) message.flags |= 32768;
        message.message = text;
        message.peer_id = new TLRPC.TL_peerChat();
        message.peer_id.chat_id = 55;
        return message;
    }
}
