package one.axgram.core.settings;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.os.Bundle;
import android.text.InputType;
import android.text.InputFilter;
import android.text.TextUtils;
import android.util.SparseArray;
import android.view.Gravity;
import android.view.View;
import android.view.ViewParent;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.text.Collator;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;
import com.exteragram.messenger.plugins.analyzer.AnalyzerReport;
import com.exteragram.messenger.plugins.analyzer.AnalyzerDiff;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.ChatObject;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.R;
import org.telegram.messenger.browser.Browser;
import org.telegram.tgnet.TLRPC;
import org.telegram.ui.DialogsActivity;
import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.ActionBarMenuItem;
import org.telegram.ui.ActionBar.AlertDialog;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Cells.TextCheckCell;
import org.telegram.ui.Components.AvatarDrawable;
import org.telegram.ui.Components.BackupImageView;
import org.telegram.ui.Components.EditTextBoldCursor;
import org.telegram.ui.Components.Switch;
import org.telegram.ui.Components.UItem;
import org.telegram.ui.Components.UniversalRecyclerView;
import one.axgram.core.appearance.AxIconPack;

public class AxPluginsSettingsActivity extends BaseFragment {
    private static final int PICK_PLUGIN = 101;
    private static final int CATALOG_SORT = 201;
    private static final int CATALOG_REFRESH = 202;
    private static final int CATALOG_OPEN_SOURCE = 203;
    private static final int CATALOG_SHARE = 204;
    private static final int CATALOG_COPY = 205;
    private static final int CATALOG_REMOVE = 206;
    private static final int MAX_BYTES = 2_000_000;
    private static final String YTILITIES = "https://t.me/ytility";
    private static final String LOGIC_PLUGINS = "https://t.me/logicplugins";
    private final Object customSettingsPanelTag = new Object();

    private LinearLayout rows;
    private ActionBarMenuItem searchItem;
    private ActionBarMenuItem catalogMenu;
    private JSONArray installed;
    private JSONObject runtimeState;
    private LinearLayout mainControls;
    private LinearLayout engineControls;
    private TextCheckCell mainSwitch;
    private final SparseArray<TextCheckCell> engineSwitches = new SparseArray<>();
    private String query = "";
    private String settingsPlugin;
    private final ArrayList<Integer> settingsPath = new ArrayList<>();
    private final ArrayList<String> settingsTitles = new ArrayList<>();
    private int settingsRequest;
    private boolean engineSettings;
    private boolean catalogOpen;
    private boolean catalogLoading;
    private int catalogScanPage;
    private boolean catalogPluginDownloading;
    private int catalogRequest;
    private int catalogLimit = 40;
    private boolean moreChannelRows;
    private String catalogCategory = "";
    private boolean catalogSortByName;
    private JSONArray catalogSources;
    private JSONObject catalogRepository;
    private AxTelegramPluginSource telegramSource;

    private interface Operation {
        void run(PyObject manager) throws Exception;
    }

    @Override
    public View createView(Context context) {
        actionBar.setTitle(LocaleController.getString(R.string.AxPlugins));
        actionBar.setBackButtonImage(R.drawable.ic_ab_back);
        searchItem = actionBar.createMenu().addItem(0, R.drawable.outline_header_search)
                .setIsSearchField(true).setActionBarMenuItemSearchListener(new ActionBarMenuItem.ActionBarMenuItemSearchListener() {
                    @Override
                    public void onTextChanged(EditText field) {
                        filterPlugins(field.getText().toString());
                    }

                    @Override
                    public void onSearchCollapse() {
                        filterPlugins("");
                    }
                });
        searchItem.setSearchFieldHint(LocaleController.getString(R.string.Search));
        catalogMenu = actionBar.createMenu().addItem(1, R.drawable.ic_ab_other);
        catalogMenu.setContentDescription(LocaleController.getString(R.string.AxPluginsCatalogActions));
        catalogMenu.addSubItem(CATALOG_SORT, R.drawable.msg_search, LocaleController.getString(R.string.AxPluginsCatalogSort));
        catalogMenu.addSubItem(CATALOG_REFRESH, LocaleController.getString(R.string.AxPluginsCatalogRefresh));
        catalogMenu.addSubItem(CATALOG_OPEN_SOURCE, R.drawable.msg_openin, LocaleController.getString(R.string.AxPluginsCatalogOpenSource));
        catalogMenu.addSubItem(CATALOG_SHARE, R.drawable.msg_share, LocaleController.getString(R.string.AxPluginsCatalogShare));
        catalogMenu.addSubItem(CATALOG_COPY, R.drawable.msg_copy, LocaleController.getString(R.string.AxPluginsCatalogCopy));
        catalogMenu.addSubItem(CATALOG_REMOVE, R.drawable.msg_delete, LocaleController.getString(R.string.AxPluginsCatalogRemove));
        catalogMenu.setVisibility(View.GONE);
        actionBar.setActionBarMenuOnItemClick(new ActionBar.ActionBarMenuOnItemClick() {
            @Override
            public void onItemClick(int id) {
                if (id == -1) {
                    if (catalogOpen) {
                        closeCatalogPage();
                    } else if (settingsPlugin == null && !engineSettings) {
                        finishFragment();
                    } else {
                        backFromSettings();
                    }
                } else if (catalogOpen && catalogRepository != null) {
                    onCatalogAction(id);
                }
            }
        });
        ScrollView scroll = new ScrollView(context);
        scroll.setBackgroundColor(getThemedColor(Theme.key_windowBackgroundGray));
        scroll.setFillViewport(true);
        rows = new LinearLayout(context);
        int padding = AndroidUtilities.dp(16);
        rows.setPadding(padding, padding, padding, padding);
        rows.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(rows);
        scroll.getViewTreeObserver().addOnScrollChangedListener(() -> {
            if (isFinished || fragmentView != scroll || !catalogOpen || !moreChannelRows
                    || scroll.getScrollY() + scroll.getHeight() + AndroidUtilities.dp(240) < rows.getHeight()) return;
            moreChannelRows = false;
            int y = scroll.getScrollY();
            int request = catalogRequest;
            scroll.post(() -> {
                if (isFinished || fragmentView != scroll || !catalogOpen || request != catalogRequest) return;
                catalogLimit += 40;
                renderCatalog();
                scroll.scrollTo(0, y);
            });
        });
        fragmentView = scroll;
        refresh();
        return fragmentView;
    }

    private String root() {
        return AxPluginRuntime.root();
    }

    private void execute(Operation operation) {
        AxPluginRuntime.WORKER.execute(() -> {
            try {
                AxPluginRuntime.start();
                operation.run(AxPluginRuntime.manager());
            } catch (Exception | LinkageError error) {
                AndroidUtilities.runOnUIThread(() -> {
                    if (!isFinished && getParentActivity() != null) {
                        Toast.makeText(getParentActivity(), "Ошибка плагина: " + error.getMessage(), Toast.LENGTH_LONG).show();
                    }
                });
                if (error instanceof com.chaquo.python.PyException) {
                    refresh();
                }
            }
        });
    }

    private void refresh() {
        AxPluginRuntime.WORKER.execute(() -> {
            try {
                AxPluginRuntime.start();
                PyObject manager = AxPluginRuntime.manager();
                JSONObject state = new JSONObject(manager.callAttr("runtime_status", root()).toString());
                JSONArray entries = new JSONArray(manager.callAttr("plugins", root()).toString());
                AndroidUtilities.runOnUIThread(() -> {
                    if (!isFinished && getParentActivity() != null) {
                        installed = entries;
                        runtimeState = state;
                        if (catalogOpen) {
                            return;
                        }
                        if (engineSettings) {
                            renderEngineSettings();
                        } else if (settingsPlugin == null) {
                            render(entries);
                        }
                    }
                });
            } catch (Exception | LinkageError error) {
                AndroidUtilities.runOnUIThread(() -> {
                    if (!isFinished && getParentActivity() != null && settingsPlugin == null && !catalogOpen) {
                        installed = null;
                        rows.removeAllViews();
                        label("Ошибка списка плагинов: " + error.getMessage());
                    }
                });
            }
        });
    }

    private void label(String text) {
        label(rows, text, 14, Theme.key_windowBackgroundWhiteGrayText, false);
    }

    private void label(LinearLayout parent, String text, int size, int color, boolean heading) {
        TextView view = new TextView(parent.getContext());
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(getThemedColor(color));
        if (heading) {
            view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        }
        int inset = AndroidUtilities.dp(16);
        view.setPadding(inset, AndroidUtilities.dp(7), inset, AndroidUtilities.dp(7));
        parent.addView(view);
    }

    private LinearLayout panel() {
        LinearLayout panel = new LinearLayout(rows.getContext());
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(Theme.createRoundRectDrawable(AndroidUtilities.dp(18),
                getThemedColor(Theme.key_windowBackgroundWhite)));
        panel.setClipToOutline(true);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.bottomMargin = AndroidUtilities.dp(12);
        rows.addView(panel, params);
        return panel;
    }

    private TextView button(LinearLayout parent, String text, int color, Runnable action) {
        TextView button = new TextView(parent.getContext());
        button.setText(text);
        button.setTextSize(15);
        button.setTextColor(getThemedColor(color));
        button.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        button.setMinHeight(AndroidUtilities.dp(46));
        int inset = AndroidUtilities.dp(16);
        button.setPadding(inset, AndroidUtilities.dp(7), inset, AndroidUtilities.dp(7));
        button.setBackground(Theme.getSelectorDrawable(false));
        button.setOnClickListener(view -> action.run());
        parent.addView(button, new LinearLayout.LayoutParams(-1, -2));
        return button;
    }

    private LinearLayout cardHeader(LinearLayout card, String key, String name, String subtitle) {
        Context context = card.getContext();
        LinearLayout header = new LinearLayout(context);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPaddingRelative(AndroidUtilities.dp(14), AndroidUtilities.dp(13),
                AndroidUtilities.dp(12), AndroidUtilities.dp(11));
        BackupImageView image = new BackupImageView(context);
        AvatarDrawable initials = new AvatarDrawable();
        initials.setInfo(key.hashCode(), name, null);
        image.setRoundRadius(AndroidUtilities.dp(12));
        image.setImageDrawable(initials);
        header.addView(image, new LinearLayout.LayoutParams(AndroidUtilities.dp(42), AndroidUtilities.dp(42)));
        LinearLayout text = new LinearLayout(context);
        text.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams textLayout = new LinearLayout.LayoutParams(0, -2, 1);
        textLayout.setMarginStart(AndroidUtilities.dp(12));
        header.addView(text, textLayout);
        TextView title = new TextView(context);
        title.setText(name);
        title.setTextSize(16);
        title.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        title.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteBlackText));
        title.setMaxLines(2);
        title.setEllipsize(TextUtils.TruncateAt.END);
        text.addView(title);
        if (!subtitle.isEmpty()) {
            TextView meta = new TextView(context);
            meta.setText(subtitle);
            meta.setTextSize(13);
            meta.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteGrayText));
            meta.setMaxLines(2);
            meta.setEllipsize(TextUtils.TruncateAt.END);
            text.addView(meta);
        }
        card.addView(header, new LinearLayout.LayoutParams(-1, -2));
        return header;
    }

    private LinearLayout cardActions(LinearLayout card) {
        View divider = new View(card.getContext());
        divider.setBackgroundColor(getThemedColor(Theme.key_divider));
        LinearLayout.LayoutParams line = new LinearLayout.LayoutParams(-1, 1);
        line.setMarginStart(AndroidUtilities.dp(14));
        line.setMarginEnd(AndroidUtilities.dp(14));
        card.addView(divider, line);
        LinearLayout actions = new LinearLayout(card.getContext());
        actions.setGravity(Gravity.CENTER_VERTICAL);
        actions.setPaddingRelative(AndroidUtilities.dp(6), 0, AndroidUtilities.dp(6), 0);
        card.addView(actions, new LinearLayout.LayoutParams(-1, -2));
        return actions;
    }

    private void cardAction(LinearLayout actions, int icon, int title, int color, Runnable action) {
        ImageButton view = new ImageButton(actions.getContext());
        String label = LocaleController.getString(title);
        view.setImageResource(AxIconPack.resolve(icon));
        view.setImageTintList(ColorStateList.valueOf(getThemedColor(color)));
        view.setScaleType(ImageView.ScaleType.CENTER);
        view.setContentDescription(label);
        if (android.os.Build.VERSION.SDK_INT >= 26) view.setTooltipText(label);
        view.setBackground(Theme.getSelectorDrawable(false));
        view.setOnClickListener(button -> action.run());
        actions.addView(view, new LinearLayout.LayoutParams(0, AndroidUtilities.dp(48), 1));
    }

    private void cardSwitch(LinearLayout header, String name, String id, boolean enabled, boolean available) {
        Switch toggle = new Switch(header.getContext(), getResourceProvider());
        toggle.setColors(Theme.key_switchTrack, Theme.key_switchTrackChecked,
                Theme.key_windowBackgroundWhite, Theme.key_windowBackgroundWhite);
        toggle.setContentDescription(name);
        toggle.setChecked(enabled, false);
        toggle.setEnabled(available);
        toggle.setAlpha(available ? 1f : 0.45f);
        toggle.setBackground(Theme.getSelectorDrawable(false));
        toggle.setOnClickListener(view -> {
            if (enabled) {
                applyPluginSwitch(toggle, id, false, null);
            } else {
                toggle.setEnabled(false);
                execute(manager -> {
                    try {
                        JSONObject plan = new JSONObject(manager.callAttr("package_prompt", root(), id).toString());
                        JSONArray packages = plan.getJSONArray("packages");
                        StringBuilder text = new StringBuilder(LocaleController.getString(R.string.AxPluginsUnknownSourcesWarning));
                        if (packages.length() > 0) {
                            text.append("\n\n").append(LocaleController.getString(R.string.AxPluginsPackagePrompt))
                                    .append(" (").append(AndroidUtilities.formatFileSize(plan.getLong("size"))).append(")");
                            for (int i = 0; i < packages.length(); i++) {
                                text.append("\n• ").append(packages.getString(i));
                            }
                        }
                        AndroidUtilities.runOnUIThread(() -> {
                            if (isFinished || getParentActivity() == null) return;
                            dialog().setTitle(LocaleController.getString(R.string.AxPluginsConfirmEnable))
                                    .setMessage(text.toString())
                                    .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                                    .setPositiveButton(LocaleController.getString(R.string.Enable),
                                            (dialog, which) -> applyPluginSwitch(toggle, id, true, plan.optString("token"))).show();
                        });
                    } finally {
                        AndroidUtilities.runOnUIThread(() -> toggle.setEnabled(true));
                    }
                });
            }
        });
        header.addView(toggle, new LinearLayout.LayoutParams(AndroidUtilities.dp(54), AndroidUtilities.dp(48)));
    }

    private void applyPluginSwitch(Switch toggle, String id, boolean enable, String token) {
        toggle.setChecked(enable, true);
        toggle.setEnabled(false);
        execute(manager -> {
            try {
                if (enable) {
                    manager.callAttr("package_prompt", root(), id, token);
                    manager.callAttr("enable", root(), id);
                } else {
                    manager.callAttr("disable", id, root());
                }
            } finally {
                // Let the native toggle finish its animation before rebuilding the card.
                AndroidUtilities.runOnUIThread(this::refresh, 240);
            }
        });
    }

    private void shareSource(String url) {
        Intent share = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, url);
        getParentActivity().startActivity(Intent.createChooser(share, null));
    }

    private AlertDialog.Builder dialog() {
        return new AlertDialog.Builder(getParentActivity(), getResourceProvider());
    }

    private EditTextBoldCursor dialogInput() {
        EditTextBoldCursor input = new EditTextBoldCursor(getParentActivity());
        input.setSingleLine(true);
        input.setTextSize(16);
        input.setTextColor(getThemedColor(Theme.key_dialogTextBlack));
        input.setHintTextColor(getThemedColor(Theme.key_dialogTextHint));
        input.setCursorColor(getThemedColor(Theme.key_dialogTextBlack));
        input.setBackground(Theme.createEditTextDrawable(getParentActivity(),
                getThemedColor(Theme.key_dialogInputField), getThemedColor(Theme.key_dialogInputFieldActivated)));
        return input;
    }

    private LinearLayout dialogInputContainer(EditText input) {
        LinearLayout container = new LinearLayout(getParentActivity());
        int inset = AndroidUtilities.dp(24);
        container.setPadding(inset, AndroidUtilities.dp(8), inset, 0);
        container.addView(input, new LinearLayout.LayoutParams(-1, AndroidUtilities.dp(48)));
        return container;
    }

    private TextCheckCell runtimeSwitch(LinearLayout panel, int title, boolean checked, boolean divider, String method) {
        TextCheckCell toggle = new TextCheckCell(panel.getContext(), getResourceProvider());
        toggle.setTextAndCheck(LocaleController.getString(title), checked, divider);
        toggle.setBackground(Theme.getSelectorDrawable(false));
        toggle.setOnClickListener(view -> {
            boolean value = !toggle.isChecked();
            Runnable apply = () -> {
                toggle.setChecked(value);
                toggle.setEnabled(false);
                execute(manager -> {
                    try {
                        manager.callAttr(method, root(), value);
                    } finally {
                        AndroidUtilities.runOnUIThread(() -> toggle.setEnabled(true));
                        refresh();
                    }
                });
            };
            if (title == R.string.AxPluginsUnknownSources && value) {
                dialog()
                        .setTitle(LocaleController.getString(R.string.AxPluginsUnknownSources))
                        .setMessage(LocaleController.getString(R.string.AxPluginsUnknownSourcesWarning))
                        .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                        .setPositiveButton(LocaleController.getString(R.string.AxPluginsAllow), (dialog, which) -> apply.run())
                        .show();
            } else {
                apply.run();
            }
        });
        panel.addView(toggle);
        return toggle;
    }

    private void syncSwitch(TextCheckCell toggle, boolean value) {
        if (toggle.isEnabled() && toggle.isChecked() != value) {
            toggle.setChecked(value);
        }
    }

    private void filterPlugins(String value) {
        query = value.trim().toLowerCase(Locale.ROOT);
        if (catalogOpen && catalogRepository != null) {
            catalogLimit = 40;
            renderCatalog();
        } else if (installed != null && settingsPlugin == null && !engineSettings && !catalogOpen) {
            render(installed);
        }
    }

    private void render(JSONArray entries) {
        boolean engineEnabled = runtimeState.optBoolean("enabled");
        boolean safeMode = runtimeState.optBoolean("safe_mode");
        boolean compact = runtimeState.optBoolean("compact_view");
        boolean developer = runtimeState.optBoolean("developer_mode");
        if (mainControls != null && rows.getChildAt(0) == mainControls) {
            syncSwitch(mainSwitch, engineEnabled);
            rows.removeViews(1, rows.getChildCount() - 1);
        } else {
            rows.removeAllViews();
            mainControls = panel();
            mainSwitch = runtimeSwitch(mainControls, R.string.AxPluginsEngineEnabled, engineEnabled, true, "set_engine_enabled");
            button(mainControls, LocaleController.getString(R.string.AxPluginsEngineSettings),
                    Theme.key_windowBackgroundWhiteBlueText, this::openEngineSettings);
        }
        if (safeMode) {
            LinearLayout recovery = panel();
            label(recovery, LocaleController.getString(R.string.AxPluginsSafeModeActive),
                    15, Theme.key_windowBackgroundWhiteBlackText, true);
            label(recovery, LocaleController.getString(R.string.AxPluginsSafeModeHint),
                    14, Theme.key_windowBackgroundWhiteGrayText, false);
            button(recovery, LocaleController.getString(R.string.AxPluginsExitSafeMode),
                    Theme.key_windowBackgroundWhiteBlueText, this::confirmExitSafeMode);
        }
        String interrupted = runtimeState.optString("interrupted_plugin");
        if (!interrupted.isEmpty()) {
            label(LocaleController.formatString(R.string.AxPluginsInterrupted, interrupted));
        }
        LinearLayout library = panel();
        catalogSource(library, R.drawable.msg_folders, LocaleController.getString(R.string.AxPluginsCatalog),
                LocaleController.getString(R.string.AxPluginsCatalogIntro), true, this::openCatalog);
        button(library, LocaleController.getString(R.string.AxPluginsImportFile) + ", .icons", Theme.key_windowBackgroundWhiteBlueText, () -> {
            Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                    .setType("*/*").addCategory(Intent.CATEGORY_OPENABLE);
            startActivityForResult(intent, PICK_PLUGIN);
        });
        label(rows, LocaleController.getString(R.string.AxPluginsInstalled), 14, Theme.key_windowBackgroundWhiteBlueText, true);
        if (entries.length() == 0) {
            label(LocaleController.getString(R.string.AxPluginsEmpty));
        }
        int visible = 0;
        for (int index = 0; index < entries.length(); index++) {
            JSONObject entry = entries.optJSONObject(index);
            String id = entry.optString("__id__");
            String name = entry.optString("__name__");
            String author = entry.optString("__author__");
            String description = entry.optString("__description__");
            if (!query.isEmpty() && !(name + "\n" + id + "\n" + author + "\n" + description)
                    .toLowerCase(Locale.ROOT).contains(query)) {
                continue;
            }
            visible++;
            boolean enabled = entry.optBoolean("enabled");
            boolean pinned = entry.optBoolean("pinned");
            String origin = entry.optString("origin");
            LinearLayout card = panel();
            LinearLayout header = cardHeader(card, id, name, entry.optString("__version__", "1.0")
                    + (author.isEmpty() ? "" : "  ·  " + author));
            boolean needsXposed = entry.optBoolean("requires_xposed");
            cardSwitch(header, name, id, enabled, engineEnabled && !safeMode && !entry.optBoolean("broken")
                    && (!needsXposed || enabled));
            if (!compact && !description.isEmpty()) {
                label(card, description, 14, Theme.key_windowBackgroundWhiteBlackText, false);
            }
            if (developer) {
                label(card, "ID: " + id, 13, Theme.key_windowBackgroundWhiteGrayText, false);
            }
            if (needsXposed) {
                label(card, LocaleController.getString(R.string.AxPluginsNeedsXposed),
                        14, Theme.key_text_RedRegular, false);
            } else if (entry.optBoolean("dex_code")) {
                label(card, LocaleController.getString(runtimeState.optBoolean("art_preview")
                        ? R.string.AxPluginsArtPreview : R.string.AxPluginsDexWarning),
                        14, Theme.key_windowBackgroundWhiteGrayText, false);
            }
            String error = entry.optString("error");
            if (needsXposed && "Xposed / XC_MethodHook".equals(error)) error = "";
            if (!error.isEmpty()) {
                label(card, LocaleController.formatString(R.string.AxPluginsLastError, error),
                        14, Theme.key_text_RedRegular, false);
                button(card, LocaleController.getString(R.string.AxPluginsCompatibility),
                        Theme.key_windowBackgroundWhiteBlueText, () -> checkInstalledCompatibility(id));
            }
            LinearLayout actions = cardActions(card);
            if (!enabled && error.isEmpty()) {
                cardAction(actions, R.drawable.msg_info, R.string.AxPluginsCompatibility,
                        Theme.key_windowBackgroundWhiteGrayText, () -> checkInstalledCompatibility(id));
            }
            cardAction(actions, R.drawable.ax_icon_file_text, R.string.AxPluginsViewSource,
                    Theme.key_windowBackgroundWhiteGrayText, () -> execute(manager -> {
                        JSONObject result = new JSONObject(manager.callAttr("installed_read_source", root(), id).toString());
                        AndroidUtilities.runOnUIThread(() -> {
                            if (!catalogOpen && !engineSettings && settingsPlugin == null) showPluginSource(result);
                        });
                    }));
            cardAction(actions, pinned ? R.drawable.msg_unpin : R.drawable.msg_pin,
                    pinned ? R.string.AxPluginsUnpin : R.string.AxPluginsPin,
                    pinned ? Theme.key_windowBackgroundWhiteBlueText : Theme.key_windowBackgroundWhiteGrayText,
                    () -> execute(manager -> {
                        manager.callAttr("set_pinned", root(), id, !pinned);
                        refresh();
                    }));
            if (enabled && entry.optBoolean("has_settings")) {
                cardAction(actions, R.drawable.msg_settings, R.string.Settings,
                        Theme.key_windowBackgroundWhiteGrayText, () -> openSettings(id, name));
            }
            if (!origin.isEmpty()) {
                cardAction(actions, R.drawable.msg_openin, R.string.AxPluginsCatalogOpenSource,
                        Theme.key_windowBackgroundWhiteGrayText, () -> Browser.openUrl(getParentActivity(), origin));
                cardAction(actions, R.drawable.msg_share, R.string.AxPluginsCatalogShare,
                        Theme.key_windowBackgroundWhiteGrayText, () -> shareSource(origin));
            }
            cardAction(actions, R.drawable.msg_delete, R.string.Delete, Theme.key_text_RedRegular, () -> dialog()
                    .setTitle(LocaleController.formatString(R.string.AxPluginsConfirmDelete, name))
                    .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                    .setPositiveButton(LocaleController.getString(R.string.Delete), (dialog, which) -> execute(manager -> {
                        manager.callAttr("remove", root(), id);
                        refresh();
                    })).show());
            if (entry.optBoolean("can_revert") && !enabled) {
                button(card, LocaleController.getString(R.string.AxPluginsRevert),
                        Theme.key_windowBackgroundWhiteBlueText, () -> execute(manager -> {
                            manager.callAttr("revert_update", root(), id);
                            refresh();
                        }));
            }
            if (enabled && developer) {
                button(card, LocaleController.getString(R.string.AxPluginsReload),
                        Theme.key_windowBackgroundWhiteBlueText, () -> execute(manager -> {
                            manager.callAttr("reload_plugin", root(), id);
                            refresh();
                        }));
            }
            JSONArray menu = entry.optJSONArray("menu");
            if (menu != null) {
                for (int itemIndex = 0; itemIndex < menu.length(); itemIndex++) {
                    JSONObject item = menu.optJSONObject(itemIndex);
                    java.util.function.Consumer<Boolean> invoke = held -> execute(manager -> {
                        String result = manager.callAttr("click", id, item.optString("id"), held.booleanValue()).toString();
                        if (!result.isEmpty()) {
                            AndroidUtilities.runOnUIThread(() -> {
                                if (!isFinished && getParentActivity() != null) {
                                    dialog().setMessage(result)
                                            .setPositiveButton(LocaleController.getString(R.string.OK), null).show();
                                }
                            });
                        }
                        refresh();
                    });
                    TextView actionButton = button(card, item.optString("title"),
                            Theme.key_windowBackgroundWhiteBlueText, () -> invoke.accept(false));
                    if (item.optBoolean("long_click")) {
                        actionButton.setOnLongClickListener(v -> {
                            invoke.accept(true);
                            return true;
                        });
                    }
                }
            }
        }
        if (entries.length() > 0 && visible == 0) {
            label(LocaleController.getString(R.string.AxPluginsNoResults));
        }
    }

    private void confirmExitSafeMode() {
        dialog().setTitle(LocaleController.getString(R.string.AxPluginsExitSafeMode))
                .setMessage(LocaleController.getString(R.string.AxPluginsExitSafeModeHint))
                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                .setPositiveButton(LocaleController.getString(R.string.OK), (dialog, which) -> execute(manager -> {
                    manager.callAttr("set_safe_mode", root(), false);
                    refresh();
                })).show();
    }

    private void openCatalog() {
        if (telegramSource != null) telegramSource.cancel();
        catalogScanPage = 0;
        catalogOpen = true;
        catalogRepository = null;
        catalogSources = null;
        catalogLoading = false;
        catalogCategory = "";
        catalogSortByName = false;
        actionBar.closeSearchField();
        searchItem.setVisibility(View.GONE);
        catalogMenu.setVisibility(View.GONE);
        actionBar.setTitle(LocaleController.getString(R.string.AxPluginsCatalog));
        renderCatalog();
        int request = ++catalogRequest;
        execute(manager -> {
            JSONArray sources = new JSONArray(manager.callAttr("catalog_sources", root()).toString());
            AndroidUtilities.runOnUIThread(() -> {
                if (catalogOpen && request == catalogRequest && !isFinished) {
                    catalogSources = sources;
                    renderCatalog();
                }
            });
        });
    }

    private void closeCatalogPage() {
        if (catalogRepository != null || catalogLoading) {
            openCatalog();
        } else {
            catalogOpen = false;
            catalogRequest++;
            returnToList();
        }
    }

    private void promptCatalogSource() {
        EditTextBoldCursor url = dialogInput();
        url.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        url.setHint("https://github.com/user/repo");
        dialog()
                .setTitle(LocaleController.getString(R.string.AxPluginsAddRepository))
                .setView(dialogInputContainer(url))
                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                .setPositiveButton(LocaleController.getString(R.string.AxPluginsCatalogOpen),
                        (dialog, which) -> loadCatalogRepository(url.getText().toString()))
                .show();
    }

    private void chooseCatalogSource() {
        dialog().setTitle(LocaleController.getString(R.string.AxPluginsAddSource))
                .setItems(new CharSequence[]{
                        LocaleController.getString(R.string.AxPluginsChooseChannel),
                        LocaleController.getString(R.string.AxPluginsEnterChannelLink),
                        LocaleController.getString(R.string.AxPluginsAddRepository)
                }, (dialog, choice) -> {
                    if (choice == 0) chooseTelegramChannel();
                    else if (choice == 1) promptTelegramChannel();
                    else promptCatalogSource();
                }).show();
    }

    private void chooseTelegramChannel() {
        Bundle args = new Bundle();
        args.putBoolean("onlySelect", true);
        args.putBoolean("checkCanWrite", false);
        args.putBoolean("allowGlobalSearch", false);
        args.putInt("dialogsType", DialogsActivity.DIALOGS_TYPE_CHANNELS_ONLY);
        DialogsActivity picker = new DialogsActivity(args);
        picker.setCurrentAccount(getCurrentAccount());
        picker.setDelegate((fragment, selected, message, param, notify, date, repeat, topics) -> {
            if (!selected.isEmpty()) {
                TLRPC.Chat channel = getMessagesController().getChat(-selected.get(0).dialogId);
                String username = channel == null ? null : ChatObject.getPublicUsername(channel);
                fragment.finishFragment();
                if (username == null || username.isEmpty()) {
                    showChannelError();
                } else {
                    loadTelegramCatalog(username);
                }
            }
            return true;
        });
        presentFragment(picker);
    }

    private void promptTelegramChannel() {
        EditTextBoldCursor url = dialogInput();
        url.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        url.setHint("https://t.me/channel");
        dialog().setTitle(LocaleController.getString(R.string.AxPluginsEnterChannelLink))
                .setView(dialogInputContainer(url))
                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                .setPositiveButton(LocaleController.getString(R.string.AxPluginsCatalogOpen),
                        (dialog, which) -> loadTelegramCatalog(url.getText().toString()))
                .show();
    }

    private void showChannelError() {
        if (!isFinished && getParentActivity() != null) {
            Toast.makeText(getParentActivity(), LocaleController.getString(R.string.AxPluginsChannelError),
                    Toast.LENGTH_LONG).show();
        }
    }

    private void loadTelegramCatalog(String input) {
        loadTelegramCatalog(input, 0);
    }

    private void loadTelegramCatalog(String input, int offset) {
        if (offset > 0 && catalogRepository == null) return;
        String previous = offset > 0 ? catalogRepository.toString() : "";
        int position = offset > 0 ? fragmentView.getScrollY() : 0;
        int previousLimit = catalogLimit;
        if (catalogLoading) return;
        String username = AxTelegramPluginSource.parseUsername(input);
        if (username == null) {
            showChannelError();
            return;
        }
        if (offset == 0) {
            actionBar.closeSearchField();
            query = catalogCategory = "";
            catalogRepository = null;
            catalogScanPage = 1;
            catalogLimit = 40;
        }
        catalogLoading = true;
        int request = ++catalogRequest;
        if (catalogScanPage <= 2 || catalogScanPage % 5 == 0) renderCatalog();
        if (telegramSource == null) telegramSource = new AxTelegramPluginSource(getCurrentAccount());
        telegramSource.load(username, offset, (channel, title, files, missing, next) -> {
            if (!catalogOpen || request != catalogRequest || isFinished) return;
            if (title == null) {
                finishCatalogLoad(request, null);
                showChannelError();
                return;
            }
            execute(manager -> {
                JSONObject repository = null;
                try {
                    JSONArray candidates = new JSONArray();
                    for (AxTelegramPluginSource.Candidate file : files) {
                        candidates.put(new JSONObject().put("file", file.file == null ? "" : file.file.getAbsolutePath()).put("post", file.post)
                                .put("name", file.name).put("size", file.size).put("date", file.date));
                    }
                    PyObject source = manager.callAttr("catalog_open_channel",
                            root(), channel, title, candidates.toString(), missing, previous, next);
                    repository = new JSONObject(manager.callAttr("catalog_status", root(), source).toString());
                } finally {
                    JSONObject result = repository;
                    AndroidUtilities.runOnUIThread(() -> {
                        if (isFinished || request != catalogRequest || !catalogOpen) return;
                        int cursor = result == null ? 0 : result.optInt("next_offset");
                        if (catalogScanPage > 0 && cursor > 0 && (offset == 0 || cursor < offset)) {
                            catalogRepository = result;
                            catalogScanPage++;
                            AndroidUtilities.runOnUIThread(() -> {
                                if (request != catalogRequest || !catalogOpen || isFinished
                                        || fragmentView == null || catalogScanPage == 0) return;
                                catalogLoading = false;
                                loadTelegramCatalog(input, cursor);
                            }, 200);
                            return;
                        }
                        finishCatalogLoad(request, result, catalogScanPage > 0 ? catalogLimit
                                : (offset > 0 ? previousLimit + 40 : 40));
                        if (offset > 0 && result != null) {
                            fragmentView.post(() -> {
                                if (request == catalogRequest && !isFinished && fragmentView != null)
                                    fragmentView.scrollTo(0, position);
                            });
                        }
                    });
                }
            });
        });
    }

    private void loadCatalogRepository(String url) {
        if (url.startsWith("https://t.me/")) {
            loadTelegramCatalog(url);
            return;
        }
        if (catalogLoading) return;
        catalogLoading = true;
        int request = ++catalogRequest;
        renderCatalog();
        execute(manager -> {
            JSONObject repository = null;
            try {
                PyObject source = manager.callAttr("catalog_open", root(), url);
                repository = new JSONObject(manager.callAttr("catalog_status", root(), source).toString());
            } finally {
                JSONObject result = repository;
                AndroidUtilities.runOnUIThread(() -> finishCatalogLoad(request, result));
            }
        });
    }

    private void finishCatalogLoad(int request, JSONObject result) {
        finishCatalogLoad(request, result, 40);
    }

    private void finishCatalogLoad(int request, JSONObject result, int limit) {
        if (!catalogOpen || request != catalogRequest || isFinished) return;
        catalogLoading = false;
        catalogScanPage = 0;
        if (result != null) {
            catalogRepository = result;
            catalogLimit = limit;
            searchItem.setVisibility(View.VISIBLE);
            catalogMenu.setVisibility(View.VISIBLE);
            actionBar.setTitle(result.optString("name"));
        }
        renderCatalog();
    }

    private void renderCatalog() {
        moreChannelRows = false;
        rows.removeAllViews();
        if (catalogLoading && catalogRepository == null) {
            label(LocaleController.getString(R.string.AxPluginsCatalogLoading));
            if (catalogScanPage > 0) {
                label(LocaleController.getString(R.string.AxPluginsScanTraffic));
                button(panel(), LocaleController.getString(R.string.AxPluginsStopScan),
                        Theme.key_windowBackgroundWhiteBlueText, this::openCatalog);
                return;
            }
        }
        if (catalogRepository == null) {
            LinearLayout intro = panel();
            ImageView icon = new ImageView(rows.getContext());
            icon.setImageResource(R.drawable.msg_folders);
            icon.setImageTintList(ColorStateList.valueOf(getThemedColor(Theme.key_windowBackgroundWhiteBlueText)));
            LinearLayout.LayoutParams iconParams = new LinearLayout.LayoutParams(AndroidUtilities.dp(34), AndroidUtilities.dp(34));
            iconParams.gravity = Gravity.CENTER_HORIZONTAL;
            iconParams.topMargin = AndroidUtilities.dp(16);
            intro.addView(icon, iconParams);
            label(intro, LocaleController.getString(R.string.AxPluginsCatalogIntro), 15, Theme.key_windowBackgroundWhiteGrayText, false);

            catalogHeading(R.string.AxPluginsCatalogChannels);
            LinearLayout channels = panel();
            featuredChannel(channels, "Ytilities", YTILITIES);
            featuredChannel(channels, "LogicPlugins", LOGIC_PLUGINS);
            catalogHeading(R.string.AxPluginsCatalogYourSources);
            LinearLayout sources = panel();
            for (int i = 0; catalogSources != null && i < catalogSources.length(); i++) {
                JSONObject source = catalogSources.optJSONObject(i);
                if (source == null) continue;
                String url = source.optString("url");
                if (isFeaturedChannel(url)) continue;
                catalogSource(sources, 0, source.optString("name"),
                        LocaleController.formatPluralString("AxPluginsCatalogPluginCount", source.optInt("count")), true,
                        () -> loadCatalogRepository(url));
            }
            button(sources, LocaleController.getString(R.string.AxPluginsAddSource),
                    Theme.key_windowBackgroundWhiteBlueText, this::chooseCatalogSource);
            return;
        }

        JSONObject repository = catalogRepository;
        if (repository.optInt("missing") > 0 && !repository.has("unavailable")) {
            label(LocaleController.getString(R.string.AxPluginsChannelPartial));
        }
        if (!repository.optString("description").isEmpty()) {
            label(panel(), repository.optString("description"), 14, Theme.key_windowBackgroundWhiteGrayText, false);
        }
        ArrayList<JSONObject> plugins = sortedCatalogPlugins(repository.optJSONArray("plugins"));
        if ("telegram".equals(repository.optString("kind"))) {
            String count = LocaleController.formatPluralString("AxPluginsCatalogPluginCount", plugins.size());
            if (repository.optInt("next_offset") > 0 && !catalogLoading) {
                button(panel(), count + "  ·  " + LocaleController.getString(R.string.AxPluginsCatalogMore),
                        Theme.key_windowBackgroundWhiteBlueText, () ->
                        loadTelegramCatalog(repository.optString("url"), repository.optInt("next_offset")));
                button(panel(), LocaleController.getString(R.string.AxPluginsScanAll),
                        Theme.key_windowBackgroundWhiteBlueText, () -> {
                            if (catalogLoading || catalogRepository != repository) return;
                            catalogScanPage = 1;
                            loadTelegramCatalog(repository.optString("url"), repository.optInt("next_offset"));
                        });
                label(LocaleController.getString(R.string.AxPluginsScanTraffic));
            } else if (catalogScanPage > 0) {
                label(LocaleController.getString(R.string.AxPluginsScanTraffic));
                label(count + " · " + LocaleController.getString(R.string.AxPluginsScanPage) + " " + catalogScanPage);
                button(panel(), LocaleController.getString(R.string.AxPluginsStopScan),
                        Theme.key_windowBackgroundWhiteBlueText, () -> {
                            catalogRequest++;
                            catalogScanPage = 0;
                            catalogLoading = false;
                            if (telegramSource != null) telegramSource.cancel();
                            renderCatalog();
                        });
            } else {
                label(catalogLoading ? LocaleController.getString(R.string.AxPluginsCatalogLoading) : count);
            }
        }
        JSONArray locked = repository.optJSONArray("locked");
        if ("telegram".equals(repository.optString("kind")) && locked != null && locked.length() > 0) {
            label(LocaleController.getString(R.string.AxPluginsLockedArchives) + " · " + locked.length());
            for (int i = 0; i < Math.min(locked.length(), catalogLimit); i++) {
                JSONObject archive = locked.optJSONObject(i);
                if (archive != null) button(panel(), archive.optString("name"),
                        Theme.key_windowBackgroundWhiteBlueText, () -> previewCatalogInstall(repository, archive));
            }
        }
        addCatalogCategories(plugins);
        int matched = 0;
        for (JSONObject plugin : plugins) {
            if (!catalogCategory.isEmpty() && !catalogCategories(plugin).contains(catalogCategory)) continue;
            String name = plugin.optString("name");
            String author = plugin.optString("author");
            String description = plugin.optString("description");
            if (!query.isEmpty() && !(name + "\n" + plugin.optString("id") + "\n" + author + "\n" + description)
                    .toLowerCase(Locale.ROOT).contains(query)) continue;
            if (++matched > catalogLimit) break;
            LinearLayout card = panel();
            cardHeader(card, plugin.optString("id"), name,
                    plugin.optString("version") + (author.isEmpty() ? "" : "  ·  " + author));
            if (!description.isEmpty()) label(card, description, 14, Theme.key_windowBackgroundWhiteBlackText, false);
            if (plugin.optBoolean("requires_xposed")) {
                label(card, LocaleController.getString(R.string.AxPluginsNeedsXposed),
                        14, Theme.key_text_RedRegular, false);
            } else if (plugin.optBoolean("dex_code")) {
                label(card, LocaleController.getString(runtimeState.optBoolean("art_preview")
                        ? R.string.AxPluginsArtPreview : R.string.AxPluginsDexWarning),
                        14, Theme.key_windowBackgroundWhiteGrayText, false);
            }
            ArrayList<String> tags = new ArrayList<>();
            for (String category : catalogCategories(plugin)) tags.add(catalogCategoryTitle(category));
            if (!tags.isEmpty()) label(card, String.join("  ·  ", tags), 13, Theme.key_windowBackgroundWhiteBlueText, false);
            if (plugin.has("file_url") || plugin.has("channel_file")) {
                String state = plugin.optString("state");
                LinearLayout actions = cardActions(card);
                cardAction(actions, R.drawable.ax_icon_file_text, R.string.AxPluginsViewSource,
                        Theme.key_windowBackgroundWhiteGrayText, () -> previewCatalogSource(repository, plugin));
                if ("install".equals(state) || "update".equals(state)) {
                    int action = "update".equals(state) ? R.string.AxPluginsCatalogUpdate : R.string.AxPluginsCatalogInstall;
                    TextView primary = button(actions, LocaleController.getString(action),
                            Theme.key_windowBackgroundWhiteBlueText, () -> previewCatalogInstall(repository, plugin));
                    primary.setGravity(Gravity.CENTER);
                    primary.setLayoutParams(new LinearLayout.LayoutParams(0, AndroidUtilities.dp(48), 3));
                } else if ("installed".equals(state)) {
                    TextView status = new TextView(actions.getContext());
                    status.setText(LocaleController.formatString(R.string.AxPluginsCatalogInstalledVersion,
                            plugin.optString("installed_version")));
                    status.setGravity(Gravity.CENTER);
                    status.setTextColor(getThemedColor(Theme.key_windowBackgroundWhiteGrayText));
                    actions.addView(status, new LinearLayout.LayoutParams(0, -2, 3));
                }
            }
        }
        JSONArray unavailable = repository.optJSONArray("unavailable");
        int failed = unavailable == null ? 0 : unavailable.length();
        if (failed > 0 && "telegram".equals(repository.optString("kind"))) {
            label(LocaleController.getString(R.string.AxPluginsChannelPartial));
            for (int i = 0; i < Math.min(failed, catalogLimit); i++) {
                JSONObject item = unavailable.optJSONObject(i);
                if (item == null || item.optInt("post") <= 0) continue;
                String link = repository.optString("url") + "/" + item.optInt("post");
                button(panel(), item.optString("name") + " ↗", Theme.key_windowBackgroundWhiteBlueText,
                        () -> Browser.openUrl(getParentActivity(), link));
            }
        }
        if (!catalogLoading && failed == 0 && matched == 0 && (locked == null || locked.length() == 0)) {
            label(LocaleController.getString(repository.optInt("next_offset") > 0
                    ? R.string.AxPluginsPartialSearch : R.string.AxPluginsNoResults));
        }
        if (matched > catalogLimit || failed > catalogLimit || (locked != null && locked.length() > catalogLimit)) {
            moreChannelRows = "telegram".equals(repository.optString("kind"));
            button(panel(), LocaleController.getString(R.string.AxPluginsCatalogMore), Theme.key_windowBackgroundWhiteBlueText, () -> {
                catalogLimit += 40;
                renderCatalog();
            });
        } else if (matched > 2 && catalogScanPage == 0 && "telegram".equals(repository.optString("kind")) && repository.optInt("next_offset") > 0) {
            if (catalogLoading) {
                label(LocaleController.getString(R.string.AxPluginsCatalogLoading));
            } else {
                button(panel(), LocaleController.getString(R.string.AxPluginsCatalogMore),
                        Theme.key_windowBackgroundWhiteBlueText, () ->
                        loadTelegramCatalog(repository.optString("url"), repository.optInt("next_offset")));
            }
        }
    }

    private void catalogHeading(int title) {
        label(rows, LocaleController.getString(title), 14, Theme.key_windowBackgroundWhiteBlueText, true);
    }

    private boolean isFeaturedChannel(String url) {
        return YTILITIES.equals(url) || LOGIC_PLUGINS.equals(url);
    }

    private void featuredChannel(LinearLayout parent, String title, String url) {
        String subtitle = "@" + url.substring("https://t.me/".length());
        for (int i = 0; catalogSources != null && i < catalogSources.length(); i++) {
            JSONObject source = catalogSources.optJSONObject(i);
            if (source != null && url.equals(source.optString("url"))) {
                subtitle = LocaleController.formatPluralString("AxPluginsCatalogPluginCount", source.optInt("count"));
                break;
            }
        }
        catalogSource(parent, 0, title, subtitle, true, () -> loadCatalogRepository(url));
    }

    private void catalogSource(LinearLayout parent, int icon, String title, String subtitle, boolean divider, Runnable open) {
        LinearLayout row = new LinearLayout(parent.getContext());
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(AndroidUtilities.dp(14), AndroidUtilities.dp(8), AndroidUtilities.dp(14), AndroidUtilities.dp(8));
        row.setMinimumHeight(AndroidUtilities.dp(64));
        row.setBackground(Theme.getSelectorDrawable(false));
        row.setOnClickListener(view -> open.run());
        View image;
        if (icon != 0) {
            ImageView symbol = new ImageView(row.getContext());
            symbol.setImageResource(AxIconPack.resolve(icon));
            symbol.setScaleType(ImageView.ScaleType.CENTER);
            symbol.setImageTintList(ColorStateList.valueOf(getThemedColor(Theme.key_windowBackgroundWhiteBlueText)));
            image = symbol;
        } else {
            BackupImageView avatar = new BackupImageView(row.getContext());
            AvatarDrawable initials = new AvatarDrawable();
            initials.setInfo(title.hashCode(), title, null);
            avatar.setRoundRadius(AndroidUtilities.dp(20));
            avatar.setImageDrawable(initials);
            image = avatar;
        }
        row.addView(image, new LinearLayout.LayoutParams(AndroidUtilities.dp(40), AndroidUtilities.dp(40)));
        LinearLayout text = new LinearLayout(row.getContext());
        text.setOrientation(LinearLayout.VERTICAL);
        label(text, title, 16, Theme.key_windowBackgroundWhiteBlackText, true);
        label(text, subtitle, 13, Theme.key_windowBackgroundWhiteGrayText, false);
        row.addView(text, new LinearLayout.LayoutParams(0, -2, 1));
        parent.addView(row, new LinearLayout.LayoutParams(-1, -2));
        if (divider) {
            View line = new View(row.getContext());
            line.setBackgroundColor(getThemedColor(Theme.key_divider));
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, 1);
            params.setMarginStart(AndroidUtilities.dp(68));
            parent.addView(line, params);
        }
    }

    private ArrayList<JSONObject> sortedCatalogPlugins(JSONArray entries) {
        ArrayList<JSONObject> sorted = new ArrayList<>();
        for (int i = 0; entries != null && i < entries.length(); i++) {
            JSONObject plugin = entries.optJSONObject(i);
            if (plugin != null) sorted.add(plugin);
        }
        Collator collator = Collator.getInstance();
        Comparator<JSONObject> byName = (a, b) -> collator.compare(a.optString("name"), b.optString("name"));
        sorted.sort(catalogSortByName ? byName
                : Comparator.comparing((JSONObject plugin) -> plugin.optString("updated_at")).reversed().thenComparing(byName));
        return sorted;
    }

    private ArrayList<String> catalogCategories(JSONObject plugin) {
        ArrayList<String> result = new ArrayList<>();
        JSONArray categories = plugin.optJSONArray("category");
        for (int i = 0; categories != null && i < categories.length(); i++) {
            String key = categories.optString(i);
            if (!key.isEmpty()) result.add(key);
        }
        return result;
    }

    private String catalogCategoryTitle(String key) {
        if (key.isEmpty()) return LocaleController.getString(R.string.AxPluginsCategoryAll);
        for (com.exteragram.messenger.plugins.catalog.PluginCategory value :
                com.exteragram.messenger.plugins.catalog.PluginCategory.values()) {
            if (value.getId().equals(key)) return LocaleController.getString(value.getTitleRes());
        }
        return key;
    }

    private void addCatalogCategories(ArrayList<JSONObject> plugins) {
        LinkedHashSet<String> categories = new LinkedHashSet<>();
        categories.add("");
        for (JSONObject plugin : plugins) categories.addAll(catalogCategories(plugin));
        if (categories.size() < 2) return;
        HorizontalScrollView bar = new HorizontalScrollView(rows.getContext());
        bar.setHorizontalScrollBarEnabled(false);
        LinearLayout tabs = new LinearLayout(rows.getContext());
        bar.addView(tabs);
        for (String category : categories) {
            boolean selected = category.equals(catalogCategory);
            TextView chip = new TextView(rows.getContext());
            chip.setText(catalogCategoryTitle(category));
            chip.setTextColor(getThemedColor(selected ? Theme.key_windowBackgroundWhiteBlueText : Theme.key_windowBackgroundWhiteGrayText));
            chip.setTextSize(14);
            chip.setPadding(AndroidUtilities.dp(14), AndroidUtilities.dp(9), AndroidUtilities.dp(14), AndroidUtilities.dp(9));
            chip.setBackground(Theme.createSimpleSelectorRoundRectDrawable(AndroidUtilities.dp(16),
                    getThemedColor(selected ? Theme.key_listSelector : Theme.key_windowBackgroundWhite),
                    getThemedColor(Theme.key_listSelector)));
            chip.setSelected(selected);
            chip.setOnClickListener(view -> {
                catalogCategory = category;
                catalogLimit = 40;
                renderCatalog();
            });
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -2);
            params.setMarginEnd(AndroidUtilities.dp(6));
            tabs.addView(chip, params);
        }
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.bottomMargin = AndroidUtilities.dp(12);
        rows.addView(bar, params);
    }

    private void onCatalogAction(int action) {
        JSONObject repository = catalogRepository;
        String url = repository.optString("url");
        String homepage = repository.optString("homepage");
        String link = homepage.isEmpty() ? url : homepage;
        if (action == CATALOG_SORT) {
            dialog().setTitle(LocaleController.getString(R.string.AxPluginsCatalogSort))
                    .setItems(new CharSequence[]{LocaleController.getString(R.string.AxPluginsCatalogSortRecent),
                            LocaleController.getString(R.string.AxPluginsCatalogSortName)}, (dialog, which) -> {
                        catalogSortByName = which == 1;
                        renderCatalog();
                    }).show();
        } else if (action == CATALOG_REFRESH) {
            loadCatalogRepository(url);
        } else if (action == CATALOG_OPEN_SOURCE) {
            Browser.openUrl(getParentActivity(), link);
        } else if (action == CATALOG_SHARE) {
            shareSource(url);
        } else if (action == CATALOG_COPY) {
            AndroidUtilities.addToClipboard(url);
        } else if (action == CATALOG_REMOVE) {
            execute(manager -> {
                manager.callAttr("catalog_remove", root(), url);
                AndroidUtilities.runOnUIThread(() -> {
                    if (catalogOpen && catalogRepository == repository && !isFinished) openCatalog();
                });
            });
        }
    }

    private boolean allowUnknownImport() {
        if (runtimeState.optBoolean("unknown_sources")) return true;
        dialog()
                .setTitle(LocaleController.getString(R.string.AxPluginsUnknownSources))
                .setMessage(LocaleController.getString(R.string.AxPluginsImportBlocked))
                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                .setPositiveButton(LocaleController.getString(R.string.AxPluginsEngineSettings), (dialog, which) -> {
                    catalogOpen = false;
                    catalogRequest++;
                    openEngineSettings();
                })
                .show();
        return false;
    }

    private void previewCatalogInstall(JSONObject repository, JSONObject entry) {
        previewCatalogInstall(repository, entry, null);
    }

    private void previewCatalogInstall(JSONObject repository, JSONObject entry, String password) {
        if (catalogPluginDownloading || !allowUnknownImport()) return;
        catalogPluginDownloading = true;
        int request = catalogRequest;
        Toast.makeText(getParentActivity(), LocaleController.getString(R.string.AxPluginsCatalogChecking), Toast.LENGTH_SHORT).show();
        execute(manager -> {
            try {
                JSONObject preview = new JSONObject(manager.callAttr("catalog_inspect_install",
                        root(), repository.optString("url"), entry.toString(), password).toString());
                AndroidUtilities.runOnUIThread(() -> {
                    if (catalogOpen && request == catalogRequest && !isFinished && getParentActivity() != null) {
                        if (preview.optBoolean("password_required")) {
                            requestArchivePassword(preview, entered -> {
                                if (catalogOpen && request == catalogRequest && !isFinished)
                                    previewCatalogInstall(repository, entry, entered);
                            });
                            return;
                        }
                        confirmInstall(preview.optString("source"), preview.optJSONObject("metadata"), repository,
                                preview.optString("installed_version"), preview.optString("installed_sha256"));
                    }
                });
            } finally {
                AndroidUtilities.runOnUIThread(() -> catalogPluginDownloading = false);
            }
        });
    }

    private void previewCatalogSource(JSONObject repository, JSONObject entry) {
        if (catalogPluginDownloading) return;
        catalogPluginDownloading = true;
        int request = catalogRequest;
        execute(manager -> {
            try {
                JSONObject result = new JSONObject(manager.callAttr("catalog_read_source",
                        repository.optString("url"), entry.toString()).toString());
                AndroidUtilities.runOnUIThread(() -> {
                    if (catalogOpen && request == catalogRequest) showPluginSource(result);
                });
            } finally {
                AndroidUtilities.runOnUIThread(() -> catalogPluginDownloading = false);
            }
        });
    }

    private void showPluginSource(JSONObject result) {
        if (isFinished || getParentActivity() == null) return;
        JSONObject metadata = result.optJSONObject("metadata");
        String author = metadata.optString("__author__");
        String details = metadata.optString("__name__") + "  ·  " + metadata.optString("__version__", "1.0")
                + (author.isEmpty() ? "" : "\n" + author);
        presentFragment(new AxPluginSourceActivity(metadata.optString("__id__"), details, result.optString("source")));
    }

    private void checkInstalledCompatibility(String id) {
        execute(manager -> {
            JSONArray missing = new JSONArray(manager.callAttr("installed_compatibility", root(), id).toString());
            AndroidUtilities.runOnUIThread(() -> {
                if (isFinished || getParentActivity() == null || catalogOpen || engineSettings || settingsPlugin != null) return;
                dialog().setTitle(LocaleController.getString(R.string.AxPluginsCompatibility))
                        .setMessage(compatibilityText(missing))
                        .setPositiveButton(LocaleController.getString(R.string.OK), null).show();
            });
        });
    }

    private String compatibilityText(JSONArray missing) {
        if (missing.length() == 0) return LocaleController.getString(R.string.AxPluginsCompatibilityNoGaps);
        StringBuilder text = new StringBuilder(LocaleController.getString(R.string.AxPluginsCompatibilityGaps));
        int shown = Math.min(missing.length(), 15);
        for (int i = 0; i < shown; i++) text.append("\n• ").append(missing.optString(i));
        if (shown < missing.length()) {
            text.append("\n").append(LocaleController.formatString(R.string.AxPluginsCompatibilityMore, missing.length() - shown));
        }
        return text.toString();
    }

    private void openEngineSettings() {
        engineSettings = true;
        actionBar.closeSearchField();
        searchItem.setVisibility(View.GONE);
        catalogMenu.setVisibility(View.GONE);
        actionBar.setTitle(LocaleController.getString(R.string.AxPluginsEngineSettings));
        renderEngineSettings();
    }

    private void renderEngineSettings() {
        boolean firstRender = engineControls == null || rows.getChildAt(0) != engineControls;
        if (firstRender) {
            rows.removeAllViews();
            engineControls = panel();
            engineSwitches.clear();
        }
        engineSwitch(R.string.AxPluginsDeveloperMode, "developer_mode", true, "set_developer_mode");
        engineSwitch(R.string.AxPluginsCompactView, "compact_view", true, "set_compact_view");
        engineSwitch(R.string.AxPluginsUnknownSources, "unknown_sources", true, "set_unknown_sources");
        engineSwitch(R.string.AxPluginsStaticAnalysis, "static_analysis", true, "set_static_analysis");
        engineSwitch(R.string.AxPluginsSafeMode, "safe_mode", false, "set_safe_mode");
        if (firstRender) {
            label(LocaleController.getString(R.string.AxPluginsSafeModeHint));
            button(panel(), LocaleController.getString(R.string.AxPluginsSdkCredit),
                    Theme.key_windowBackgroundWhiteBlueText, () -> Browser.openUrl(getParentActivity(),
                            "https://github.com/exteraSquad/exteraGram"));
            label(panel(), LocaleController.formatString(R.string.AxPluginsPythonVersion,
                    runtimeState.optString("python_version")), 15, Theme.key_windowBackgroundWhiteBlackText, false);
        }
    }

    private void engineSwitch(int title, String key, boolean divider, String method) {
        boolean checked = runtimeState.optBoolean(key);
        TextCheckCell toggle = engineSwitches.get(title);
        if (toggle == null) {
            engineSwitches.put(title, runtimeSwitch(engineControls, title, checked, divider, method));
        } else {
            syncSwitch(toggle, checked);
        }
    }

    protected final void openSettings(String id, String title) {
        settingsPath.clear();
        settingsTitles.clear();
        settingsTitles.add(title);
        loadSettings(id, title);
    }

    void refreshVisibleSettings(String id) {
        if (id.equals(settingsPlugin) && actionBar != null && getParentActivity() != null) {
            loadSettings(id, actionBar.getTitle());
        }
    }

    private void loadSettings(String id, String title) {
        int request = ++settingsRequest;
        String path = new JSONArray(settingsPath).toString();
        execute(manager -> {
            JSONArray fields;
            try {
                fields = new JSONArray(manager.callAttr("settings", id, path).toString());
            } catch (Exception error) {
                AndroidUtilities.runOnUIThread(() -> {
                    if (!isFinished && request == settingsRequest) returnToList();
                });
                throw error;
            }
            AndroidUtilities.runOnUIThread(() -> {
                if (!isFinished && request == settingsRequest && getParentActivity() != null) {
                    settingsPlugin = id;
                    actionBar.closeSearchField();
                    searchItem.setVisibility(View.GONE);
                    actionBar.setTitle(title);
                    renderSettings(id, fields);
                }
            });
        });
    }

    private void renderSettings(String id, JSONArray fields) {
        rows.removeAllViews();
        LinearLayout settings = panel();
        settings.setTag(customSettingsPanelTag);
        for (int i = 0; i < fields.length(); i++) {
            JSONObject field = fields.optJSONObject(i);
            int index = field.optInt("index");
            String title = field.optString("title");
            String subtext = field.optString("subtext");
            View interaction = null;
            switch (field.optString("type")) {
                case "Switch":
                    TextCheckCell toggle = new TextCheckCell(settings.getContext(), getResourceProvider());
                    if (subtext.isEmpty()) {
                        toggle.setTextAndCheck(title, field.optBoolean("value"), i < fields.length() - 1);
                    } else {
                        toggle.setTextAndValueAndCheck(title, subtext, field.optBoolean("value"), true, i < fields.length() - 1);
                        subtext = "";
                    }
                    toggle.setBackground(Theme.getSelectorDrawable(false));
                    toggle.setOnClickListener(view -> {
                        boolean checked = !toggle.isChecked();
                        toggle.setChecked(checked);
                        updateSetting(id, index, checked, 200);
                    });
                    settings.addView(toggle);
                    interaction = toggle;
                    break;
                case "Input":
                case "EditText":
                    String value = field.optString("value");
                    interaction = button(settings, value.isEmpty() ? title : title + " · " + value,
                            Theme.key_windowBackgroundWhiteBlueText, () -> {
                        EditTextBoldCursor editor = dialogInput();
                        boolean multiline = field.optBoolean("multiline");
                        int maxLength = field.optInt("max_length");
                        if (maxLength > 0) editor.setFilters(new InputFilter[]{new InputFilter.LengthFilter(maxLength)});
                        if (multiline) {
                            editor.setSingleLine(false);
                            editor.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
                            editor.setMinLines(3);
                            editor.setMaxLines(7);
                        }
                        editor.setHint(title);
                        editor.setText(value);
                        LinearLayout container = dialogInputContainer(editor);
                        if (multiline) {
                            editor.setLayoutParams(new LinearLayout.LayoutParams(-1, -2));
                        }
                        dialog().setTitle(title).setView(container)
                                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                                .setPositiveButton(LocaleController.getString(R.string.OK), (dialog, which) ->
                                        updateSetting(id, index, editor.getText().toString(), 0)).show();
                    });
                    break;
                case "Selector":
                    JSONArray items = field.optJSONArray("items");
                    if (items == null || items.length() == 0) break;
                    CharSequence[] choices = new CharSequence[items.length()];
                    for (int option = 0; option < choices.length; option++) choices[option] = items.optString(option);
                    int current = field.optInt("value", -1);
                    String selected = current >= 0 && current < choices.length ? choices[current].toString() : "";
                    interaction = button(settings, selected.isEmpty() ? title : title + " · " + selected,
                            Theme.key_windowBackgroundWhiteBlueText, () -> dialog().setTitle(title)
                                    .setItems(choices, (dialog, which) -> updateSetting(id, index, which, 0)).show());
                    break;
                case "Text":
                    boolean subpage = field.optBoolean("subpage");
                    int color = field.optBoolean("red") ? Theme.key_text_RedRegular
                            : field.optBoolean("accent") || subpage || field.optBoolean("clickable")
                                    ? Theme.key_windowBackgroundWhiteBlueText : Theme.key_windowBackgroundWhiteBlackText;
                    if (field.optBoolean("clickable") || subpage || field.optBoolean("long_click")) {
                        TextView action = button(settings, subpage ? title + "  ›" : title, color, () -> {});
                        action.setOnClickListener(view -> runSettingAction(id, index, view, false, subpage ? title : null));
                        interaction = action;
                        break;
                    }
                    label(settings, title, 15, color, false);
                    break;
                case "Divider":
                    View divider = new View(settings.getContext());
                    divider.setBackgroundColor(getThemedColor(Theme.key_divider));
                    settings.addView(divider, new LinearLayout.LayoutParams(-1, AndroidUtilities.dp(1)));
                    if (!title.isEmpty()) label(settings, title, 13, Theme.key_windowBackgroundWhiteGrayText, false);
                    break;
                case "Custom":
                    interaction = renderCustomSetting(settings, id, index, field);
                    break;
                default:
                    label(settings, title, 14, Theme.key_windowBackgroundWhiteBlueText, true);
            }
            if (interaction != null && field.optBoolean("long_click")) {
                interaction.setOnLongClickListener(view -> {
                    runSettingAction(id, index, view, true, null);
                    return true;
                });
            }
            if (interaction instanceof TextView) {
                TextView text = (TextView) interaction;
                String icon = field.optString("icon");
                int iconId = icon.isEmpty() ? 0 : text.getResources().getIdentifier(
                        icon, "drawable", text.getContext().getPackageName());
                if (iconId != 0) {
                    text.setCompoundDrawablesRelativeWithIntrinsicBounds(AxIconPack.resolve(iconId), 0, 0, 0);
                    text.setCompoundDrawableTintList(ColorStateList.valueOf(text.getCurrentTextColor()));
                    text.setCompoundDrawablePadding(AndroidUtilities.dp(12));
                }
            }
            if (!subtext.isEmpty()) {
                label(settings, subtext, 14, Theme.key_windowBackgroundWhiteGrayText, false);
            }
        }
    }

    private View renderCustomSetting(LinearLayout panel, String id, int index, JSONObject field) {
        String subpage = field.optBoolean("subpage")
                ? LocaleController.getString(R.string.Settings) : null;
        if (field.optBoolean("native_item")) {
            try {
                ArrayList<UItem> items = new ArrayList<>(1);
                UniversalRecyclerView list = new UniversalRecyclerView(panel.getContext(), getCurrentAccount(),
                        getClassGuid(), (target, adapter) -> target.addAll(items),
                        (item, view, position, x, y) -> {
                            if (field.optBoolean("clickable") || subpage != null) {
                                runSettingAction(id, index, view, false, subpage, item);
                            }
                        }, (item, view, position, x, y) -> {
                            if (!field.optBoolean("long_click")) return false;
                            runSettingAction(id, index, view, true, null, item);
                            return true;
                        }, getResourceProvider());
                UItem item = Python.getInstance().getModule("plugin_manager")
                        .callAttr("custom_setting_item", id, index, panel.getContext(), list,
                                getCurrentAccount(), getClassGuid(), getResourceProvider()).toJava(UItem.class);
                if (item != null) {
                    if (item.view != null && (field.optBoolean("clickable") || subpage != null)) {
                        item.view.setOnClickListener(view -> runSettingAction(id, index, view, false, subpage, item));
                    }
                    if (item.view != null && field.optBoolean("long_click")) {
                        item.view.setOnLongClickListener(view -> {
                            runSettingAction(id, index, view, true, null, item);
                            return true;
                        });
                    }
                    items.add(item);
                    list.setNestedScrollingEnabled(false);
                    list.adapter.update(false);
                    panel.addView(list, new LinearLayout.LayoutParams(-1, -2));
                    return null;
                }
            } catch (RuntimeException error) {
                org.telegram.messenger.FileLog.e(error);
            }
        }
        if (field.optBoolean("direct_view")) {
            try {
                View custom = Python.getInstance().getModule("plugin_manager")
                        .callAttr("custom_setting_view", id, index, panel.getContext()).toJava(View.class);
                ViewParent parent = custom == null ? null : custom.getParent();
                if (parent instanceof LinearLayout && ((LinearLayout) parent).getTag() == customSettingsPanelTag
                        && parent.getParent() == null) {
                    // A settings refresh may reuse the same view after detaching its old panel.
                    ((LinearLayout) parent).removeView(custom);
                    parent = null;
                }
                if (custom != null && parent == null && custom != panel && custom != rows) {
                    panel.addView(custom, new LinearLayout.LayoutParams(-1, -2));
                    if (field.optBoolean("clickable") || subpage != null) {
                        custom.setOnClickListener(view -> runSettingAction(id, index, view, false, subpage));
                    }
                    return custom;
                }
            } catch (RuntimeException error) {
                org.telegram.messenger.FileLog.e(error);
            }
        }
        label(panel, LocaleController.getString(R.string.AxPluginsCustomUnsupported),
                14, Theme.key_windowBackgroundWhiteGrayText, false);
        return null;
    }

    private void runSettingAction(String id, int index, View view, boolean longClick, String subpage) {
        runSettingAction(id, index, view, longClick, subpage, null);
    }

    private void runSettingAction(String id, int index, View view, boolean longClick, String subpage, UItem item) {
        int request = settingsRequest;
        execute(manager -> {
            String result = manager.callAttr("click_setting", id, index, view, longClick, item).toString();
            AndroidUtilities.runOnUIThread(() -> {
                if (isFinished || request != settingsRequest || getParentActivity() == null) return;
                if (subpage != null) {
                    settingsPath.add(index);
                    settingsTitles.add(subpage);
                    loadSettings(id, subpage);
                } else if (!result.isEmpty()) {
                    dialog().setMessage(result).setPositiveButton(LocaleController.getString(R.string.OK), null).show();
                }
            });
        });
    }

    private void updateSetting(String id, int index, Object value, long refreshDelay) {
        String title = actionBar.getTitle();
        int request = settingsRequest;
        execute(manager -> {
            manager.callAttr("change_setting", id, index, value);
            AndroidUtilities.runOnUIThread(() -> {
                if (!isFinished && request == settingsRequest && id.equals(settingsPlugin)) {
                    loadSettings(id, title);
                }
            }, refreshDelay);
        });
    }

    @Override
    public boolean onBackPressed(boolean invoked) {
        if (catalogOpen) {
            if (invoked) closeCatalogPage();
            return false;
        }
        if (settingsPlugin == null && !engineSettings) {
            return super.onBackPressed(invoked);
        }
        if (!invoked) return false;
        backFromSettings();
        return false;
    }

    private void returnToList() {
        settingsRequest++;
        settingsPath.clear();
        settingsTitles.clear();
        settingsPlugin = null;
        engineSettings = false;
        searchItem.setVisibility(View.VISIBLE);
        catalogMenu.setVisibility(View.GONE);
        actionBar.setTitle(LocaleController.getString(R.string.AxPlugins));
        refresh();
    }

    private void backFromSettings() {
        if (settingsPlugin != null && !settingsPath.isEmpty()) {
            settingsPath.remove(settingsPath.size() - 1);
            settingsTitles.remove(settingsTitles.size() - 1);
            loadSettings(settingsPlugin, settingsTitles.get(settingsTitles.size() - 1));
        } else {
            returnToList();
        }
    }

    @Override
    public void onFragmentDestroy() {
        catalogRequest++;
        catalogScanPage = 0;
        if (telegramSource != null) telegramSource.cancel();
        super.onFragmentDestroy();
    }

    private View installDetails(JSONObject metadata, JSONObject repository, String installedVersion) {
        LinearLayout content = new LinearLayout(getParentActivity());
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(AndroidUtilities.dp(8), 0, AndroidUtilities.dp(8), AndroidUtilities.dp(10));
        String author = metadata.optString("__author__");
        String version = metadata.optString("__version__", "1.0");
        String subtitle = metadata.optString("__id__") + " · " + version + (author.isEmpty() ? "" : "\n" + author);
        label(content, subtitle, 14, Theme.key_dialogTextGray2, false);
        if (metadata.optBoolean("dex_code")) {
            label(content, LocaleController.getString(R.string.AxPluginsArtPreview), 14, Theme.key_dialogTextBlack, true);
        }
        String origin = repository == null ? LocaleController.getString(R.string.AxPluginsLocalFile)
                : repository.optString("name", repository.optString("url"));
        label(content, LocaleController.formatString(R.string.AxPluginsInstallOrigin, origin),
                14, Theme.key_dialogTextGray2, false);
        if (!installedVersion.isEmpty()) {
            label(content, LocaleController.formatString(R.string.AxPluginsCatalogUpdateVersions, installedVersion, version),
                    14, Theme.key_dialogTextBlack, false);
        }
        String description = metadata.optString("__description__");
        if (!description.isEmpty()) {
            label(content, description, 14, Theme.key_dialogTextBlack, false);
        }
        if (metadata.has("modules")) {
            label(content, LocaleController.formatString(R.string.AxPluginsModules, metadata.optInt("modules")),
                    14, Theme.key_dialogTextGray2, false);
            JSONArray libraries = metadata.optJSONArray("libraries");
            if (libraries != null && libraries.length() > 0) {
                label(content, LocaleController.getString(R.string.AxPluginsLibraries),
                        15, Theme.key_dialogTextBlack, true);
                for (int i = 0; i < libraries.length(); i++) {
                    label(content, libraries.optString(i), 14, Theme.key_dialogTextGray2, false);
                }
            }
        }
        JSONArray dependencies = metadata.optJSONArray("required_plugins");
        if (dependencies != null && dependencies.length() > 0) {
            label(content, LocaleController.getString(R.string.AxPluginsRequired), 15, Theme.key_dialogTextBlack, true);
            for (int i = 0; i < dependencies.length(); ++i) {
                JSONObject dep = dependencies.optJSONObject(i);
                if (dep == null) continue;
                int status;
                switch (dep.optString("state")) {
                    case "active": status = R.string.AxPluginsDepActive; break;
                    case "installed": status = R.string.AxPluginsDepInstalled; break;
                    case "outdated": status = R.string.AxPluginsDepOutdated; break;
                    case "missing": status = R.string.AxPluginsDepMissing; break;
                    default: status = R.string.AxPluginsDepInvalid;
                }
                String installedDependency = dep.optString("version");
                label(content, dep.optString("id") + " " + dep.optString("constraint") + " · "
                        + LocaleController.getString(status) + (installedDependency.isEmpty() ? "" : " " + installedDependency),
                        14, Theme.key_dialogTextBlack, false);
                String link = dep.optString("link");
                if (status != R.string.AxPluginsDepActive && status != R.string.AxPluginsDepInstalled
                        && link.matches("https://(t[.]me|telegram[.]me)/[a-zA-Z0-9_]{4,32}(/[0-9]+)?")) {
                    button(content, link, Theme.key_windowBackgroundWhiteBlueText, () -> {
                        if (getParentActivity() != null)
                            org.telegram.messenger.browser.Browser.openUrl(getParentActivity(), link);
                    });
                }
            }
        }
        JSONArray missing = metadata.optJSONArray("compatibility_gaps");
        if (missing != null && missing.length() > 0) {
            label(content, LocaleController.getString(R.string.AxPluginsCompatibility),
                    15, Theme.key_dialogTextBlack, true);
            label(content, compatibilityText(missing), 13, Theme.key_dialogTextGray2, false);
        }
        JSONObject analysis = metadata.optJSONObject("analysis");
        if (analysis == null) return content;
        label(content, LocaleController.getString(R.string.AxPluginsStaticAnalysis), 15, Theme.key_dialogTextBlack, true);
        JSONObject nativeResult = analysis.optJSONObject("native");
        if (nativeResult == null) {
            label(content, LocaleController.getString(R.string.AxPluginsNativeUnavailable), 13, Theme.key_dialogTextGray2, false);
        } else {
            addNativeAnalysis(content, nativeResult);
        }
        JSONArray findings = analysis.optJSONArray("findings");
        AnalyzerReport report = analysis.has("report") ? AnalyzerReport.Companion.parse(analysis.optString("report")) : null;
        AnalyzerDiff diff = analysis.has("diff") ? AnalyzerDiff.Companion.parse(analysis.optString("diff")) : null;
        if (findings != null) {
            for (int i = 0; i < findings.length(); i++) {
                String rule = findings.optString(i);
                addAnalysisFinding(content, rule, report, diff == null ? null : diff.getChanges().get(rule));
            }
        }
        if (analysis.optBoolean("incomplete")) {
            label(content, LocaleController.getString(R.string.AxPluginsAnalysisIncomplete), 13, Theme.key_dialogTextGray2, false);
        } else if (findings != null && findings.length() == 0 && nativeResult != null
                && nativeResult.optJSONObject("rows") != null && nativeResult.optJSONObject("rows").length() == 0
                && !nativeResult.optBoolean("partial")) {
            label(content, LocaleController.getString(R.string.AxPluginsAnalysisNoFindings), 13, Theme.key_dialogTextGray2, false);
        }
        return content;
    }

    private void addNativeAnalysis(LinearLayout content, JSONObject report) {
        JSONObject rows = report.optJSONObject("rows");
        if (rows == null) return;
        JSONObject titles = new JSONObject();
        try (InputStream input = content.getContext().getAssets().open("plugin_analyzer/texts.json")) {
            ByteArrayOutputStream data = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int n; (n = input.read(buf)) > 0;) data.write(buf, 0, n);
            titles = new JSONObject(data.toString("UTF-8")).getJSONObject("statements");
        } catch (Exception ignored) {}
        String lang = LocaleController.getInstance().getCurrentLocale().getLanguage();
        for (java.util.Iterator<String> it = rows.keys(); it.hasNext();) {
            String id = it.next();
            JSONObject row = rows.optJSONObject(id);
            if (row == null) continue;
            JSONObject translations = titles.optJSONObject(id);
            JSONArray strings = translations != null ? translations.optJSONArray(lang) : null;
            if (strings == null && translations != null) strings = translations.optJSONArray("en");
            String title = strings == null ? id : strings.optString(0, id);
            if (row.optBoolean("changed")) title += " · " + LocaleController.getString(R.string.AxPluginsNewRule);
            label(content, title, 14, row.optInt("severity") >= 2 ? Theme.key_text_RedBold : Theme.key_dialogTextBlack, true);
            if (strings != null) label(content, strings.optString(1), 13, Theme.key_dialogTextGray2, false);
        }
        if (report.optBoolean("partial")) label(content, LocaleController.getString(R.string.AxPluginsAnalysisIncomplete),
                13, Theme.key_dialogTextGray2, false);
    }

    private void addAnalysisFinding(LinearLayout parent, String finding, AnalyzerReport report, AnalyzerDiff.Change change) {
        int title = analysisLabel(finding);
        if (title == 0) return;
        LinearLayout group = new LinearLayout(parent.getContext());
        group.setOrientation(LinearLayout.VERTICAL);
        String text = LocaleController.getString(title) + (change == null ? "" :
                " · " + LocaleController.getString(R.string.AxPluginsNewRule));
        TextView toggle = button(group, text + "  ▾", Theme.key_windowBackgroundWhiteBlueText, () -> {});
        StringBuilder details = new StringBuilder(LocaleController.getString(analysisDescription(finding)));
        if (change != null) {
            details.append("\n\n").append(LocaleController.getString(R.string.AxPluginsNewCalls))
                    .append(" · ").append(android.text.TextUtils.join(", ", change.getNewValues()));
        }
        AnalyzerReport.Finding row = report == null ? null : report.getFindings().get(finding);
        if (row != null) {
            for (AnalyzerReport.Evidence ev : row.getEvidence()) {
                AnalyzerReport.Artifact file = report.getArtifacts().get(ev.getArtifact());
                if (file != null) details.append("\n").append(file.getName()).append(":")
                        .append(ev.getLine()).append(" · ").append(ev.getSymbol());
            }
            int more = row.getEvidenceTotal() - row.getEvidence().size();
            if (more > 0) details.append("\n+").append(more);
        }
        label(group, details.toString(), 13, Theme.key_dialogTextGray2, false);
        View detail = group.getChildAt(1);
        detail.setVisibility(View.GONE);
        toggle.setOnClickListener(view -> {
            boolean expand = detail.getVisibility() != View.VISIBLE;
            detail.setVisibility(expand ? View.VISIBLE : View.GONE);
            toggle.setText(text + (expand ? "  ▴" : "  ▾"));
        });
        parent.addView(group);
    }

    private static int analysisDescription(String finding) {
        switch (finding) {
            case "files": return R.string.AxPluginsAnalysisFilesDetail;
            case "network": return R.string.AxPluginsAnalysisNetworkDetail;
            case "background": return R.string.AxPluginsAnalysisBackgroundDetail;
            case "device": return R.string.AxPluginsAnalysisDeviceDetail;
            case "hooks": return R.string.AxPluginsAnalysisHooksDetail;
            case "messages": return R.string.AxPluginsAnalysisMessagesDetail;
            default: return R.string.AxPluginsAnalysisIncomplete;
        }
    }

    private static int analysisLabel(String finding) {
        switch (finding) {
            case "files": return R.string.AxPluginsAnalysisFiles;
            case "network": return R.string.AxPluginsAnalysisNetwork;
            case "background": return R.string.AxPluginsAnalysisBackground;
            case "device": return R.string.AxPluginsAnalysisDevice;
            case "hooks": return R.string.AxPluginsAnalysisHooks;
            case "messages": return R.string.AxPluginsAnalysisMessages;
            case "dynamic": return R.string.AxPluginsAnalysisDynamic;
            default: return 0;
        }
    }

    private void confirmInstall(String source, JSONObject metadata, JSONObject repository,
                                String installedVersion, String installedHash) {
        boolean update = !installedHash.isEmpty();
        String origin = repository == null ? "" : repository.optString("url");
        dialog()
                .setTitle(metadata.optString("__name__"))
                .setView(installDetails(metadata, repository, installedVersion))
                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                .setPositiveButton(LocaleController.getString(update ? R.string.AxPluginsCatalogUpdate
                        : R.string.AxPluginsCatalogInstall), (dialog, which) -> execute(manager -> {
                    if (update && repository == null) {
                        manager.callAttr("update_local", root(), source, installedHash);
                    } else if (update) {
                        manager.callAttr("catalog_update", root(), origin, source, installedHash);
                    } else {
                        manager.callAttr("install", root(), source, origin);
                    }
                    refresh();
                    JSONObject updatedRepository = repository == null ? null : new JSONObject(
                            manager.callAttr("catalog_status", root(), repository.toString()).toString());
                    AndroidUtilities.runOnUIThread(() -> {
                        if (!isFinished && getParentActivity() != null) {
                            Toast.makeText(getParentActivity(), LocaleController.getString(update
                                            ? R.string.AxPluginsCatalogUpdateSuccess : R.string.AxPluginsInstallSuccess),
                                    Toast.LENGTH_SHORT).show();
                            if (catalogOpen && catalogRepository == repository && updatedRepository != null) {
                                catalogRepository = updatedRepository;
                                renderCatalog();
                            }
                        }
                    });
                }))
                .show();
    }

    @Override
    public void onActivityResultFragment(int request, int result, Intent data) {
        super.onActivityResultFragment(request, result, data);
        if (request != PICK_PLUGIN || result != Activity.RESULT_OK || data == null || data.getData() == null) {
            return;
        }
        execute(manager -> {
            String encoded;
            try (InputStream stream = ApplicationLoader.applicationContext.getContentResolver().openInputStream(data.getData())) {
                if (stream == null) {
                    throw new IOException("Файл недоступен");
                }
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] buffer = new byte[8192];
                int count;
                while ((count = stream.read(buffer)) != -1) {
                    if (bytes.size() + count > MAX_BYTES) {
                        throw new IOException("Файл больше 2 МБ");
                    }
                    bytes.write(buffer, 0, count);
                }
                one.axgram.core.appearance.AxImportedIcons pack =
                        one.axgram.core.appearance.AxImportedIcons.parse(ApplicationLoader.applicationContext, bytes.toByteArray());
                if (pack != null) {
                    AndroidUtilities.runOnUIThread(() -> {
                        if (isFinished || getParentActivity() == null) return;
                        dialog().setTitle(pack.name)
                            .setMessage("Применить набор иконок? Совпадений с ресурсами AxGram — " + pack.count()
                                + ". Вернуть встроенные можно в разделе «Оформление» → «Набор иконок».")
                            .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                            .setPositiveButton("Применить", (d,w) -> execute(unused -> {
                                pack.save(ApplicationLoader.applicationContext);
                                AndroidUtilities.runOnUIThread(() -> {
                                    one.axgram.core.appearance.AxImportedIcons.activate(pack);
                                    Toast.makeText(ApplicationLoader.applicationContext, pack.name + " · Применено", Toast.LENGTH_SHORT).show();
                                });
                            })).show();
                    });
                    return;
                }
                if (!runtimeState.optBoolean("unknown_sources")) {
                    AndroidUtilities.runOnUIThread(() -> {
                        if (!isFinished && getParentActivity()!=null) allowUnknownImport();
                    });
                    return;
                }
                encoded = android.util.Base64.encodeToString(bytes.toByteArray(), android.util.Base64.NO_WRAP);
            }
            previewLocal(manager, encoded, null);
        });
    }

    private void requestArchivePassword(JSONObject result, org.telegram.messenger.Utilities.Callback<String> onPassword) {
        EditTextBoldCursor input = dialogInput();
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setSaveEnabled(false);
        input.setHint(LocaleController.getString(R.string.AxPluginsPassword));
        dialog().setTitle(LocaleController.getString(result.optBoolean("retry")
                        ? R.string.AxPluginsPasswordRetry : R.string.AxPluginsPassword))
                .setView(dialogInputContainer(input))
                .setNegativeButton(LocaleController.getString(R.string.Cancel), null)
                .setPositiveButton(LocaleController.getString(R.string.OK), (d, which) -> {
                    String entered = input.getText().toString();
                    input.setText("");
                    onPassword.run(entered);
                }).show();
    }

    private void previewLocal(PyObject manager, String encoded, String password) throws Exception {
        JSONObject result = new JSONObject(manager.callAttr("prepare_local_file", encoded, password).toString());
        if (result.optBoolean("password_required")) {
            AndroidUtilities.runOnUIThread(() -> {
                if (isFinished || getParentActivity() == null) return;
                requestArchivePassword(result, entered -> execute(next -> previewLocal(next, encoded, entered)));
            });
            return;
        }
        String source = result.getString("source");
        JSONObject metadata = new JSONObject(manager.callAttr("inspect_local", root(), source).toString());
        AndroidUtilities.runOnUIThread(() -> {
            if (!isFinished && getParentActivity() != null) {
                confirmInstall(source, metadata, null, metadata.optString("installed_version"), metadata.optString("installed_hash"));
            }
        });
    }
}
