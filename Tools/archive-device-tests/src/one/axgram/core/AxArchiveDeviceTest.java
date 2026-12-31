package one.axgram.core;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.media.MediaPlayer;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.telegram.tgnet.TLRPC;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AxArchiveDeviceTest {
    private Context context;
    private AxDeletedMessages database;
    private long owner;

    @Before
    public void setUp() {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        assertEquals("one.axgram.android.stage1", context.getPackageName());
        AxArchiveTestRunner.requireEmptyProfile(context);
        context.deleteDatabase("axgram_deleted.db");
        context.getSharedPreferences("axgram_archive_settings", Context.MODE_PRIVATE).edit().clear().commit();
        owner = 1001;
    }

    @After
    public void tearDown() {
        if (database != null) {
            database.close();
        }
        if (context != null && "one.axgram.android.stage1".equals(context.getPackageName())) {
            AxArchiveTestRunner.requireEmptyProfile(context);
            context.deleteDatabase("axgram_deleted.db");
        }
    }

    @Test
    public void openFileSurvivesCacheDeletionBeforeBackgroundCopy() throws Exception {
        File source = new File(context.getCacheDir(), "voice.ogg");
        byte[] bytes = new byte[]{1, 2, 3, 4, 5};
        try (FileOutputStream output = new FileOutputStream(source)) {
            output.write(bytes);
        }
        AxArchivedMediaFiles files = new AxArchivedMediaFiles(new File(context.getFilesDir(), "device_test_archive"));
        var worker = Executors.newSingleThreadExecutor();
        try (AxArchivedMediaFiles.Source input = files.open(source, bytes.length, null)) {
            assertNotNull(input);
            assertTrue(source.delete());
            File saved = worker.submit(() -> {
                try (AxArchivedMediaFiles.Prepared prepared = files.prepare(1001, -55, 7, input)) {
                    return prepared.commit();
                }
            }).get(10, TimeUnit.SECONDS);
            try (FileInputStream restored = new FileInputStream(saved)) {
                byte[] result = new byte[bytes.length];
                assertEquals(bytes.length, restored.read(result));
                assertArrayEquals(bytes, result);
            }
            files.delete(saved.getAbsolutePath());
            assertFalse(saved.exists());
        } finally {
            worker.shutdownNow();
        }
    }

    @Test
    public void realSqliteMigrationKeepsOldOwnerAfterSlotReuse() {
        try (SQLiteDatabase legacy = context.openOrCreateDatabase("axgram_deleted.db", Context.MODE_PRIVATE, null)) {
            legacy.execSQL("CREATE TABLE deleted_messages (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    + "account INTEGER NOT NULL, dialog_id INTEGER NOT NULL, message_id INTEGER NOT NULL,"
                    + "sender_id INTEGER NOT NULL, date INTEGER NOT NULL, deleted_at INTEGER NOT NULL, text TEXT,"
                    + "dialog_title TEXT, data BLOB NOT NULL, UNIQUE(account, dialog_id, message_id))");
            legacy.execSQL("INSERT INTO deleted_messages (account,dialog_id,message_id,sender_id,date,deleted_at,data)"
                    + " VALUES (0,-55,7,77,100,200,X'01020304')");
            legacy.setVersion(2);
        }
        database = new AxDeletedMessages(context, account -> owner);
        assertEquals(1, database.getTotalCount(0));
        owner = 2002;
        assertEquals(0, database.getTotalCount(0));
        database.clearAll(0);
        owner = 1001;
        assertEquals(1, database.getTotalCount(0));
        try (Cursor row = database.getReadableDatabase().rawQuery("SELECT owner_id,data FROM deleted_messages", null)) {
            assertTrue(row.moveToFirst());
            assertEquals(1001, row.getLong(0));
            assertArrayEquals(new byte[]{1, 2, 3, 4}, row.getBlob(1));
        }
    }

    @Test
    public void archivedVoicePlaysAfterOriginalIsDeleted() throws Exception {
        playArchivedFixture("voice.ogg");
    }

    @Test
    public void quotaBlocksNewBytesAndKeepsExistingArchive() throws Exception {
        database = new AxDeletedMessages(context, account -> owner);
        File source = new File(context.getCacheDir(), "quota.ogg");
        try (FileOutputStream output = new FileOutputStream(source)) {
            output.write(new byte[]{1, 2, 3});
        }
        AxArchivedMediaFiles files = new AxArchivedMediaFiles(new File(context.getFilesDir(), "axgram_archive"));
        File saved = files.save(owner, -55, 7, source, 3);
        ContentValues values = new ContentValues();
        values.put("owner_id", owner);
        values.put("dialog_id", -55);
        values.put("message_id", 7);
        values.put("sender_id", 77);
        values.put("date", 100);
        values.put("deleted_at", 200);
        values.put("data", new byte[]{1, 2, 3});
        values.put("media_path", saved.getAbsolutePath());
        values.put("media_size", 3);
        database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        values.remove("media_path");
        values.remove("media_size");
        values.put("message_id", 8);
        long pending = database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        database.setMediaLimit(4);
        database.preserveMedia(0, owner, -55, 8, pending, files.open(source, 3, null));
        assertEquals(AxArchivePolicy.LIMIT_REACHED, database.getMediaInfo(0, -55, 8).state);
        assertTrue(saved.isFile());
        assertEquals(2, database.getTotalCount(0));
        database.setMediaLimit(0);
        database.preserveMedia(0, owner, -55, 8, pending, files.open(source, 3, null));
        assertEquals(AxArchivePolicy.DISABLED, database.getMediaInfo(0, -55, 8).state);
        assertTrue(saved.isFile());
        database.setMediaLimit(10);
        database.preserveMedia(0, owner, -55, 8, pending, files.open(source, 3, null));
        assertEquals(AxArchivePolicy.SAVED, database.getMediaInfo(0, -55, 8).state);
        assertEquals(6, database.getMediaBytes());
        database.clearAll(0);
    }

    @Test
    public void recoveryKeepsDatabaseReferencesAndResetsInterruptedCopy() throws Exception {
        database = new AxDeletedMessages(context, account -> owner);
        File source = new File(context.getCacheDir(), "recovery.ogg");
        try (FileOutputStream output = new FileOutputStream(source)) {
            output.write(new byte[]{1, 2, 3});
        }
        AxArchivedMediaFiles files = new AxArchivedMediaFiles(new File(context.getFilesDir(), "axgram_archive"));
        File saved = files.save(owner, -55, 7, source, 3);
        File orphan = files.save(owner, -55, 9, source, 3);
        ContentValues values = new ContentValues();
        values.put("owner_id", owner);
        values.put("dialog_id", -55);
        values.put("message_id", 7);
        values.put("sender_id", 77);
        values.put("date", 100);
        values.put("deleted_at", 200);
        values.put("data", new byte[]{1, 2, 3});
        values.put("media_path", saved.getAbsolutePath());
        values.put("media_size", 100);
        database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        values.remove("media_path");
        values.remove("media_size");
        values.put("message_id", 8);
        values.put("media_state", AxArchivePolicy.SAVING);
        database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        database.recoverMediaFiles();
        assertTrue(saved.isFile());
        assertFalse(orphan.exists());
        assertEquals(3, database.getMediaBytes());
        assertEquals(AxArchivePolicy.UNAVAILABLE, database.getMediaInfo(0, -55, 8).state);
        database.clearAll(0);
    }

    @Test
    public void delayedCopyCannotAttachBytesToRecreatedRow() throws Exception {
        database = new AxDeletedMessages(context, account -> owner);
        ContentValues values = new ContentValues();
        values.put("owner_id", owner);
        values.put("dialog_id", -55);
        values.put("message_id", 7);
        values.put("sender_id", 77);
        values.put("date", 100);
        values.put("deleted_at", 200);
        values.put("data", new byte[]{1, 2, 3});
        long oldId = database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        File source = new File(context.getCacheDir(), "stale.ogg");
        try (FileOutputStream output = new FileOutputStream(source)) {
            output.write(new byte[]{1, 2, 3});
        }
        AxArchivedMediaFiles files = new AxArchivedMediaFiles(new File(context.getFilesDir(), "device_test_archive"));
        AxArchivedMediaFiles.Source input = files.open(source, 3, null);
        database.getWritableDatabase().delete("deleted_messages", "id=?", new String[]{String.valueOf(oldId)});
        long newId = database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        assertTrue(newId > oldId);
        database.preserveMedia(0, owner, -55, 7, oldId, input);
        try (Cursor row = database.getReadableDatabase().rawQuery(
                "SELECT media_path FROM deleted_messages WHERE id=?", new String[]{String.valueOf(newId)})) {
            assertTrue(row.moveToFirst());
            assertTrue(row.isNull(0));
        }
    }

    @Test
    public void archivedVideoPlaysAfterOriginalIsDeleted() throws Exception {
        playArchivedFixture("video.mp4");
    }

    private void playArchivedFixture(String name) throws Exception {
        File source = new File(context.getCacheDir(), name);
        try (var input = InstrumentationRegistry.getInstrumentation().getContext().getAssets().open(name);
             FileOutputStream output = new FileOutputStream(source)) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
        }
        AxArchivedMediaFiles files = new AxArchivedMediaFiles(new File(context.getFilesDir(), "device_test_archive"));
        File saved = files.save(owner, -55, 7, source, source.length());
        assertNotNull(saved);
        assertTrue(source.delete());
        MediaPlayer player = new MediaPlayer();
        CountDownLatch completed = new CountDownLatch(1);
        try {
            player.setVolume(0, 0);
            player.setOnCompletionListener(ignored -> completed.countDown());
            player.setDataSource(saved.getAbsolutePath());
            player.prepare();
            assertTrue(player.getDuration() > 0);
            player.start();
            assertTrue("Archived media did not complete playback", completed.await(10, TimeUnit.SECONDS));
        } finally {
            player.release();
            files.delete(saved.getAbsolutePath());
        }
    }

    @Test
    public void voiceMetadataAndArchivedPathSurviveDatabaseReopen() throws Exception {
        database = new AxDeletedMessages(context, account -> owner);
        TLRPC.TL_message message = new TLRPC.TL_message();
        message.id = 7;
        message.date = 100;
        message.flags = (1 << 8) | (1 << 9);
        message.peer_id = new TLRPC.TL_peerChat();
        message.peer_id.chat_id = 55;
        message.from_id = new TLRPC.TL_peerUser();
        message.from_id.user_id = 77;
        message.message = "";
        message.media = new TLRPC.TL_messageMediaDocument();
        message.media.flags = 1;
        TLRPC.TL_document document = new TLRPC.TL_document();
        document.id = 777;
        document.file_reference = new byte[0];
        document.mime_type = "audio/ogg";
        document.size = 3;
        TLRPC.TL_documentAttributeAudio audio = new TLRPC.TL_documentAttributeAudio();
        audio.voice = true;
        audio.duration = 4;
        document.attributes.add(audio);
        message.media.document = document;
        File source = new File(context.getCacheDir(), "fixture.ogg");
        try (FileOutputStream output = new FileOutputStream(source)) {
            output.write(new byte[]{9, 8, 7});
        }
        AxArchivedMediaFiles files = new AxArchivedMediaFiles(new File(context.getFilesDir(), "axgram_archive"));
        File saved = files.save(owner, -55, 7, source, 3);
        assertTrue(source.delete());
        ContentValues values = new ContentValues();
        values.put("owner_id", owner);
        values.put("dialog_id", -55);
        values.put("message_id", 7);
        values.put("sender_id", 77);
        values.put("date", 100);
        values.put("deleted_at", 200);
        values.put("media_path", saved.getAbsolutePath());
        values.put("media_size", saved.length());
        values.put("data", AxDeletedMessageCodec.encode(message));
        database.getWritableDatabase().insertOrThrow("deleted_messages", null, values);
        database.close();
        database = new AxDeletedMessages(context, account -> owner);
        TLRPC.Message restored = database.getMessages(0, -55).get(0);
        assertEquals(saved.getAbsolutePath(), restored.attachPath);
        assertTrue(new File(restored.attachPath).isFile());
        TLRPC.Document restoredDocument = restored.media.document;
        assertEquals("audio/ogg", restoredDocument.mime_type);
        assertTrue(((TLRPC.TL_documentAttributeAudio) restoredDocument.attributes.get(0)).voice);
        files.delete(saved.getAbsolutePath());
    }
}
