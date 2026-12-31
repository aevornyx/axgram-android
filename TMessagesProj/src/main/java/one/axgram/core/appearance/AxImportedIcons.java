package one.axgram.core.appearance;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.util.AtomicFile;
import android.util.SparseArray;
import org.json.JSONObject;
import org.telegram.messenger.ApplicationLoader;
import java.io.*;
import java.util.*;
import java.util.zip.*;

public final class AxImportedIcons {
    private static volatile AxImportedIcons current;
    private static boolean requested;
    private final SparseArray<Bitmap> images = new SparseArray<>();
    private final byte[] raw;
    public final String name;

    private AxImportedIcons(byte[] bytes, JSONObject meta) throws Exception {
        raw = bytes;
        name = meta.getString("packName").trim();
        if (name.isEmpty() || name.length()>80 || meta.getInt("schemaVersion")!=1)
            throw new IOException("Invalid icon metadata");
    }

    private static AtomicFile file(Context c) {
        return new AtomicFile(new File(c.getFilesDir(),"ax-custom.icons"));
    }
    private static byte[] read(InputStream input,int limit) throws IOException {
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        byte[] buffer=new byte[8192];
        for(int n;(n=input.read(buffer))!=-1;) {
            if(n>limit-out.size()) throw new IOException("Icon pack too large");
            out.write(buffer,0,n);
        }
        return out.toByteArray();
    }
    public static AxImportedIcons parse(Context context,byte[] bytes) throws Exception {
        if(bytes.length<4 || bytes[0]!='P' || bytes[1]!='K') return null;
        if(bytes.length>2000000) throw new IOException("Archive too large");
        Map<String,byte[]> files=new HashMap<>();
        int remaining=8000000;
        try(ZipInputStream zip=new ZipInputStream(new ByteArrayInputStream(bytes))) {
            for(ZipEntry e;(e=zip.getNextEntry())!=null;) {
                String path=e.getName();
                if(!path.equals("metadata.json") && !path.matches("[A-Za-z0-9_-]+[.]png")) return null;
                if(files.size()>=1025 || files.containsKey(path)) throw new IOException("Invalid icon archive");
                byte[] blob=read(zip,Math.min(remaining,524288));
                remaining-=blob.length;
                files.put(path,blob);
            }
        }
        if(!files.containsKey("metadata.json")) return null;
        JSONObject meta=new JSONObject(new String(files.get("metadata.json"),"UTF-8"));
        JSONObject map=meta.getJSONObject("icons");
        if(map.length()>2048) throw new IOException("Too many icons");
        AxImportedIcons result=new AxImportedIcons(bytes,meta);
        Map<String,Bitmap> decoded=new HashMap<>();
        int pixels=0;
        Iterator<String> keys=map.keys();
        while(keys.hasNext()) {
            String key=keys.next(), path=map.getString(key);
            if(!key.matches("[a-z0-9_]{1,128}") || !path.endsWith(".png") || !files.containsKey(path))
                throw new IOException("Invalid icon reference");
            int id=context.getResources().getIdentifier(key,"drawable",context.getPackageName());
            if(id==0) continue;
            Bitmap bitmap=decoded.get(path);
            if(bitmap==null) {
                byte[] data=files.get(path);
                BitmapFactory.Options opts=new BitmapFactory.Options();
                opts.inJustDecodeBounds=true;
                BitmapFactory.decodeByteArray(data,0,data.length,opts);
                if(!"image/png".equals(opts.outMimeType) || opts.outWidth<1 || opts.outHeight<1
                        || opts.outWidth>512 || opts.outHeight>512 || (pixels+=opts.outWidth*opts.outHeight)>6000000)
                    throw new IOException("Invalid icon size");
                bitmap=BitmapFactory.decodeByteArray(data,0,data.length);
                if(bitmap==null) throw new IOException("Unreadable icon");
                decoded.put(path,bitmap);
            }
            result.images.put(id,bitmap);
        }
        if(result.images.size()==0) throw new IOException("No matching icons");
        return result;
    }
    public int count(){return images.size();}
    public static String activeName(){return current==null?"":current.name;}
    static AxImportedIcons active(){return current;}
    Drawable get(android.content.res.Resources res,int id) {
        Bitmap b=images.get(id);
        return b==null?null:new BitmapDrawable(res,b);
    }
    static boolean has(int id) {
        AxImportedIcons pack=current;
        return pack!=null && pack.images.get(id)!=null;
    }
    public static synchronized void load(Context c) {
        if(requested) return;
        requested=true;
        final Context app=c.getApplicationContext();
        org.telegram.messenger.Utilities.globalQueue.postRunnable(()->{
            try(FileInputStream in=file(app).openRead()) {
                AxImportedIcons pack=parse(app,read(in,2000000));
                org.telegram.messenger.AndroidUtilities.runOnUIThread(()->{
                    synchronized(AxImportedIcons.class) {
                        if(current==null && file(app).getBaseFile().exists()){
                            current=pack;
                            AxIconPack.refreshIcons();
                        }
                    }
                });
            } catch(FileNotFoundException ignored) {
            } catch(Exception error){org.telegram.messenger.FileLog.e(error);}
        });
    }
    public void save(Context context) throws IOException {
        AtomicFile target=file(context);
        FileOutputStream out=target.startWrite();
        try {out.write(raw);target.finishWrite(out);}
        catch(IOException e){target.failWrite(out);throw e;}
    }
    public static synchronized void activate(AxImportedIcons pack){
        requested=true;
        if(pack==null) file(ApplicationLoader.applicationContext).delete();
        current=pack;
        if(pack!=null) AxIconPack.setEnabled(true);
        else AxIconPack.refreshIcons();
    }
}