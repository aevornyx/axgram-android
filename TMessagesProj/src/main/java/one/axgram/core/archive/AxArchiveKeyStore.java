package one.axgram.core.archive;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.SecureRandom;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

public final class AxArchiveKeyStore {
    private static final byte[] MAGIC = {'A', 'X', 'A', 'K', '1'};
    private static final byte[] BINDING = "AxGram/archive/device-key/v1".getBytes(StandardCharsets.US_ASCII);
    private static final int KEY_SIZE = 32;
    private static final int NONCE_SIZE = 12;
    private static final int CAPSULE_SIZE = MAGIC.length + NONCE_SIZE + KEY_SIZE + 16;
    private static final Object LOCK = new Object();

    private AxArchiveKeyStore() {
    }

    public static byte[] load(Context context, boolean allowCreate)
            throws IOException, GeneralSecurityException {
        synchronized (LOCK) {
            File directory = new File(context.getNoBackupFilesDir(), "axgram_archive_keys");
            if (!directory.isDirectory() && !directory.mkdirs()) {
                throw new IOException("Archive key directory unavailable");
            }
            try (RandomAccessFile lockFile = new RandomAccessFile(new File(directory, "key.lock"), "rw");
                 FileLock ignored = lockFile.getChannel().lock()) {
                File path = new File(directory, "device-key");
                AtomicFile file = new AtomicFile(path);
                KeyStore store = KeyStore.getInstance("AndroidKeyStore");
                store.load(null);
                String alias = context.getPackageName() + ".archive.device-key.v1";
                if (path.exists() || new File(path.getPath() + ".bak").exists()) {
                    byte[] capsule = read(file);
                    if (!store.containsAlias(alias)) {
                        throw new GeneralSecurityException("Archive wrapping key is missing");
                    }
                    Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                    cipher.init(Cipher.DECRYPT_MODE, store.getKey(alias, null),
                            new GCMParameterSpec(128, Arrays.copyOfRange(capsule, MAGIC.length, MAGIC.length + NONCE_SIZE)));
                    cipher.updateAAD(BINDING);
                    byte[] key = cipher.doFinal(capsule, MAGIC.length + NONCE_SIZE, KEY_SIZE + 16);
                    if (key.length != KEY_SIZE) {
                        Arrays.fill(key, (byte) 0);
                        throw new GeneralSecurityException("Invalid archive key size");
                    }
                    return key;
                }
                if (!allowCreate) {
                    throw new GeneralSecurityException("Archive key is missing");
                }
                SecretKey wrapper;
                if (store.containsAlias(alias)) {
                    wrapper = (SecretKey) store.getKey(alias, null);
                } else {
                    KeyGenerator generator = KeyGenerator.getInstance("AES", "AndroidKeyStore");
                    generator.init(new KeyGenParameterSpec.Builder(alias,
                            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                            .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
                    wrapper = generator.generateKey();
                }
                byte[] key = new byte[KEY_SIZE];
                boolean returned = false;
                try {
                    new SecureRandom().nextBytes(key);
                    Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                    cipher.init(Cipher.ENCRYPT_MODE, wrapper);
                    cipher.updateAAD(BINDING);
                    byte[] nonce = cipher.getIV();
                    if (nonce.length != NONCE_SIZE) {
                        throw new GeneralSecurityException("Invalid archive nonce size");
                    }
                    byte[] ciphertext = cipher.doFinal(key);
                    FileOutputStream output = null;
                    try {
                        output = file.startWrite();
                        output.write(MAGIC);
                        output.write(nonce);
                        output.write(ciphertext);
                        output.getFD().sync();
                        file.finishWrite(output);
                    } catch (IOException | RuntimeException error) {
                        if (output != null) file.failWrite(output);
                        throw error;
                    }
                    returned = true;
                    return key;
                } finally {
                    if (!returned) Arrays.fill(key, (byte) 0);
                }
            }
        }
    }

    private static byte[] read(AtomicFile file) throws IOException, GeneralSecurityException {
        byte[] capsule = new byte[CAPSULE_SIZE];
        try (FileInputStream input = file.openRead()) {
            int position = 0;
            while (position < capsule.length) {
                int count = input.read(capsule, position, capsule.length - position);
                if (count < 0) throw new GeneralSecurityException("Truncated archive key");
                position += count;
            }
            if (input.read() != -1) throw new GeneralSecurityException("Invalid archive key size");
        }
        for (int i = 0; i < MAGIC.length; i++) {
            if (capsule[i] != MAGIC[i]) throw new GeneralSecurityException("Invalid archive key format");
        }
        return capsule;
    }
}
