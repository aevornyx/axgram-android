package one.axgram.core.settings;

import android.webkit.*;
import androidx.annotation.Keep;

@Keep
public final class AxWebCallbacks {
    private AxWebCallbacks() {}

    @Keep
    public interface Listener {
        void progress(WebView view, int value);
        void finished(WebView view, String url);
        void visited(WebView view, String url, boolean reload);
        boolean navigate(WebView view, String url);
        boolean request(WebView view, WebResourceRequest request);
    }

    public static WebChromeClient chrome(Listener listener) {
        return new WebChromeClient() {
            @Override public void onProgressChanged(WebView view, int value) {
                listener.progress(view, value);
            }
        };
    }

    public static WebViewClient client(Listener listener) {
        return new WebViewClient() {
            @Override public void onPageFinished(WebView view, String url) {
                listener.finished(view, url);
            }
            @Override public void doUpdateVisitedHistory(WebView view, String url, boolean reload) {
                listener.visited(view, url, reload);
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return listener.navigate(view, url);
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return listener.request(view, request);
            }
        };
    }
}
