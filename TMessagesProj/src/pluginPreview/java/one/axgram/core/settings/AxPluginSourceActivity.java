package one.axgram.core.settings;

import android.content.Context;
import android.graphics.Typeface;
import android.text.SpannableString;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.R;
import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;

import java.util.ArrayList;

import one.axgram.extra.prism4j.Prism4j;
import one.axgram.extra.ui.syntaxhighlight.Prism4jGrammarLocator;
import one.axgram.extra.ui.syntaxhighlight.Prism4jSyntaxHighlight;
import one.axgram.extra.ui.syntaxhighlight.Prism4jThemeDarkula;
import one.axgram.extra.ui.syntaxhighlight.Prism4jThemeDefault;

final class AxPluginSourceActivity extends BaseFragment {
    private static final int PAGE_LENGTH = 8_000;

    private final String fileName;
    private final String details;
    private final String source;
    private final ArrayList<Integer> pageStarts = new ArrayList<>();
    private int page;
    private ScrollView scroll;
    private TextView code;
    private TextView indicator;
    private Button previous;
    private Button next;
    private Prism4jSyntaxHighlight highlighter;

    AxPluginSourceActivity(String id, String details, String source) {
        fileName = id + ".plugin";
        this.details = details;
        this.source = source;
        pageStarts.add(0);
        int start = 0;
        while (start + PAGE_LENGTH < source.length()) {
            int end = start + PAGE_LENGTH;
            int newline = source.lastIndexOf('\n', end - 1);
            if (newline >= start + PAGE_LENGTH / 2) {
                end = newline + 1;
            } else if (Character.isLowSurrogate(source.charAt(end))) {
                end--;
            }
            pageStarts.add(end);
            start = end;
        }
        pageStarts.add(source.length());
    }

    @Override
    public View createView(Context context) {
        actionBar.setTitle(fileName);
        actionBar.setBackButtonImage(R.drawable.ic_ab_back);
        actionBar.setActionBarMenuOnItemClick(new ActionBar.ActionBarMenuOnItemClick() {
            @Override
            public void onItemClick(int id) {
                if (id == -1) finishFragment();
            }
        });
        highlighter = Prism4jSyntaxHighlight.create(new Prism4j(new Prism4jGrammarLocator()),
                Theme.getActiveTheme().isDark() ? Prism4jThemeDarkula.create() : Prism4jThemeDefault.create());

        LinearLayout layout = new LinearLayout(context);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setBackgroundColor(getThemedColor(Theme.key_windowBackgroundWhite));
        fragmentView = layout;

        TextView info = new TextView(context);
        info.setText(details);
        info.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteGrayText));
        info.setTextSize(14);
        info.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(10),
                AndroidUtilities.dp(16), AndroidUtilities.dp(10));
        layout.addView(info, new LinearLayout.LayoutParams(-1, -2));

        scroll = new ScrollView(context);
        scroll.setBackgroundColor(getThemedColor(Theme.key_windowBackgroundGray));
        layout.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        code = new TextView(context);
        code.setTypeface(Typeface.MONOSPACE);
        code.setTextSize(13);
        code.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteBlackText));
        code.setTextDirection(View.TEXT_DIRECTION_LTR);
        code.setGravity(Gravity.TOP | Gravity.LEFT);
        code.setTextIsSelectable(true);
        code.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(12),
                AndroidUtilities.dp(16), AndroidUtilities.dp(20));
        scroll.addView(code, new ScrollView.LayoutParams(-1, -2));

        if (pageStarts.size() > 2) {
            LinearLayout controls = new LinearLayout(context);
            controls.setGravity(Gravity.CENTER_VERTICAL);
            previous = pageButton(context, R.string.AxPluginsSourcePrevious, () -> showPage(page - 1));
            next = pageButton(context, R.string.AxPluginsSourceNext, () -> showPage(page + 1));
            indicator = new TextView(context);
            indicator.setGravity(Gravity.CENTER);
            indicator.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteGrayText));
            controls.addView(previous);
            controls.addView(indicator, new LinearLayout.LayoutParams(0, -2, 1));
            controls.addView(next);
            layout.addView(controls, new LinearLayout.LayoutParams(-1, -2));
        }
        showPage(page);
        return layout;
    }

    private Button pageButton(Context context, int title, Runnable action) {
        Button button = new Button(context, null, android.R.attr.borderlessButtonStyle);
        button.setText(LocaleController.getString(title));
        button.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteBlueText));
        button.setOnClickListener(view -> action.run());
        return button;
    }

    private void showPage(int index) {
        page = index;
        SpannableString text = new SpannableString(source.substring(pageStarts.get(page), pageStarts.get(page + 1)));
        highlighter.highlight("python", text, 0, text.length());
        code.setText(text);
        scroll.scrollTo(0, 0);
        if (indicator != null) {
            int count = pageStarts.size() - 1;
            indicator.setText(LocaleController.formatString(R.string.AxPluginsSourcePage, page + 1, count));
            previous.setEnabled(page > 0);
            next.setEnabled(page + 1 < count);
            previous.setAlpha(previous.isEnabled() ? 1f : 0.4f);
            next.setAlpha(next.isEnabled() ? 1f : 0.4f);
        }
    }
}
