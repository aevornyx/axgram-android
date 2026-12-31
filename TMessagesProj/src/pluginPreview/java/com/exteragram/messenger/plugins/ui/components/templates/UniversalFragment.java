package com.exteragram.messenger.plugins.ui.components.templates;

import android.content.Context;
import android.view.View;
import android.widget.FrameLayout;
import androidx.annotation.Keep;

import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Components.LayoutHelper;
import org.telegram.ui.Components.UItem;
import org.telegram.ui.Components.UniversalAdapter;
import org.telegram.ui.Components.UniversalRecyclerView;

import java.util.ArrayList;

@Keep
public class UniversalFragment extends BaseFragment {
    @Keep
    public interface UniversalFragmentDelegate {
        String getTitle();
        void beforeCreateView();
        View afterCreateView(View view);
        void onFragmentCreate();
        void onFragmentDestroy();
        void onMenuItemClick(int id);
        void fillItems(ArrayList<UItem> items, UniversalAdapter adapter);
        void onClick(UItem item, View view, int position, float x, float y);
        boolean onLongClick(UItem item, View view, int position, float x, float y);
    }

    private final UniversalFragmentDelegate delegate;
    public UniversalRecyclerView listView;

    public UniversalFragment(UniversalFragmentDelegate delegate) {
        this.delegate = delegate;
    }

    @Override
    public boolean onFragmentCreate() {
        if (!super.onFragmentCreate()) return false;
        delegate.onFragmentCreate();
        return true;
    }

    @Override
    public View createView(Context context) {
        delegate.beforeCreateView();
        actionBar.setTitle(delegate.getTitle());
        actionBar.setBackButtonImage(org.telegram.messenger.R.drawable.ic_ab_back);
        actionBar.setActionBarMenuOnItemClick(new ActionBar.ActionBarMenuOnItemClick() {
            @Override
            public void onItemClick(int id) {
                if (id == -1) finishFragment();
                else delegate.onMenuItemClick(id);
            }
        });
        FrameLayout frame = new FrameLayout(context);
        fragmentView = frame;
        frame.setBackgroundColor(getThemedColor(Theme.key_windowBackgroundGray));
        listView = new UniversalRecyclerView(this, delegate::fillItems, delegate::onClick, delegate::onLongClick);
        frame.addView(listView, LayoutHelper.createFrame(LayoutHelper.MATCH_PARENT, LayoutHelper.MATCH_PARENT));
        View result = delegate.afterCreateView(frame);
        if (result != null) fragmentView = result;
        return fragmentView;
    }

    @Override
    public void onFragmentDestroy() {
        try {
            delegate.onFragmentDestroy();
        } finally {
            super.onFragmentDestroy();
        }
    }
}
