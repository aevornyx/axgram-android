from functools import wraps


def adapt_custom_saved_messages(plugin, callback):
    @wraps(callback)
    def run(param):
        if not plugin.get_setting("enable_custom_saved_messages", False):
            return
        configured_peer = getattr(plugin, "custom_saved_chat_id", None)
        if type(configured_peer) is not int or configured_peer == 0:
            return
        current = param.args
        messages, from_my_name, notify, schedule_date, peer, _, forum, _ = current
        param.args = [messages, from_my_name, False, notify, schedule_date, peer, forum]
        try:
            callback(param)
            if param.args[5] == configured_peer:
                current[4] = configured_peer
        finally:
            param.args = current
    return run


class XposedHook:
    """Common marker for callbacks supported by the registered UI dispatcher."""


class MethodHook(XposedHook):
    def before_hooked_method(self, param):
        pass

    def after_hooked_method(self, param):
        pass


class MethodReplacement(MethodHook):
    def before_hooked_method(self, param):
        param.setResult(self.replace_hooked_method(param))


def _condition(text, reference):
    """Compile the supported expression subset once. No object traversal or arbitrary calls."""
    import ast
    import operator
    import re
    if not isinstance(text,str) or len(text)>1024:
        raise ValueError("Invalid filter expression")
    tokens = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|!=|&&|\|\||!""")
    ops = {"&&":" and ", "||":" or ", "!":" not "}
    expr = tokens.sub(lambda m:ops.get(m[0],m[0]), text).strip()
    try:
        tree = ast.parse(expr,mode="eval")
    except (SyntaxError,RecursionError) as error:
        raise ValueError("Invalid filter syntax") from error
    if sum(1 for _ in ast.walk(tree))>128:
        raise ValueError("Filter too complex")
    names = {"true":True,"false":False,"null":None,"object":reference}
    comparisons = {ast.Eq:operator.eq,ast.NotEq:operator.ne,ast.Lt:operator.lt,
                   ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge}
    def build(n):
        if isinstance(n,ast.Constant) and type(n.value) in (str,int,float,bool,type(None)):
            return lambda p:n.value
        if isinstance(n,ast.Name) and n.id in names:
            return lambda p:names[n.id]
        if isinstance(n,ast.Attribute):
            if isinstance(n.value,ast.Name) and n.value.id=="param":
                if n.attr=="thisObject":
                    return lambda p:p.thisObject
                if n.attr=="result":
                    return lambda p:p.getResult()
                if n.attr=="returnEarly":
                    return lambda p:p.returnEarly
            if n.attr=="length" and ast.unparse(n.value)=="param.args":
                return lambda p:len(p.args)
        if isinstance(n,ast.Subscript) and ast.unparse(n.value)=="param.args":
            if isinstance(n.slice,ast.Constant) and type(n.slice.value) is int and n.slice.value>=0:
                return lambda p:p.args[n.slice.value]
        if isinstance(n,ast.Call) and not n.args and not n.keywords:
            method = ast.unparse(n.func)
            if method == "param.getResult":
                return lambda p:p.getResult()
            if method == "param.hasThrowable":
                return lambda p:p.hasThrowable()
            if method == "param.getThrowable":
                return lambda p:p.getThrowable()
        if isinstance(n,ast.UnaryOp):
            if isinstance(n.op,ast.USub) and isinstance(n.operand,ast.Constant) and type(n.operand.value) in (int,float):
                return lambda p:-n.operand.value
            if isinstance(n.op,ast.Not):
                inner=build(n.operand)
                return lambda p:not inner(p)
        if isinstance(n,ast.Compare) and len(n.ops)==1 and type(n.ops[0]) in comparisons:
            compare=comparisons[type(n.ops[0])]
            left,right=build(n.left),build(n.comparators[0])
            return lambda p:compare(left(p),right(p))
        if isinstance(n,ast.BoolOp):
            combine=all if isinstance(n.op,ast.And) else any
            checks=[build(v) for v in n.values]
            return lambda p:combine(check(p) for check in checks)
        raise ValueError("Unsupported method hook condition: "+text)
    predicate=build(tree.body)
    def matches(param):
        try:
            return bool(predicate(param))
        except (IndexError,TypeError):
            return False
    return matches


def _instance_of(value, clazz):
    if isinstance(clazz, type):
        return isinstance(value, clazz)
    return bool(clazz.isInstance(value))


from dataclasses import dataclass
from enum import Enum


@dataclass
class HookFilterData:
    """SDK filter descriptor evaluated by both native and managed callbacks."""
    filter_type: str
    arg_index: int = None
    or_filters: object = None
    mvel_expression: str = None
    instance_of: object = None
    object: object = None

    def __post_init__(self):
        if self.filter_type == "condition":
            self._predicate = _condition(self.mvel_expression, self.object)

    def __call__(self, param):
        kind = self.filter_type
        if kind == "condition":
            return self._predicate(param)
        if kind == "or":
            return any(check(param) for check in self.or_filters or ())
        target, _, test = kind.partition("_")
        if target == "argument":
            if type(self.arg_index) is not int or not 0 <= self.arg_index < len(param.args):
                return False
            value = param.args[self.arg_index]
        elif target == "result":
            value = param.getResult()
        else:
            return False
        if test == "is_null":
            return value is None
        if test == "not_null":
            return value is not None
        if test == "is_true":
            return value is True
        if test == "is_false":
            return value is False
        if test == "is_instance_of":
            return value is not None and _instance_of(value,self.instance_of)
        if test == "equal":
            return value == self.object
        if test == "not_equal":
            return value != self.object
        return False


class HookFilter(Enum):
    RESULT_IS_NULL = "result_is_null"
    RESULT_NOT_NULL = "result_not_null"
    RESULT_IS_TRUE = "result_is_true"
    RESULT_IS_FALSE = "result_is_false"

    @property
    def filter_data(self):
        return HookFilterData(self.value)

    def __call__(self, param):
        return self.filter_data(param)

    @staticmethod
    def ArgumentIsNull(index):
        return HookFilterData("argument_is_null", arg_index=index)

    @staticmethod
    def ArgumentNotNull(index):
        return HookFilterData("argument_not_null", arg_index=index)

    @staticmethod
    def ArgumentEqual(index, value):
        return HookFilterData("argument_equal", arg_index=index, object=value)

    @staticmethod
    def ArgumentIsTrue(index):
        return HookFilterData("argument_is_true", arg_index=index)

    @staticmethod
    def ArgumentIsFalse(index):
        return HookFilterData("argument_is_false", arg_index=index)

    @staticmethod
    def ArgumentNotEqual(index, value):
        return HookFilterData("argument_not_equal", arg_index=index, object=value)

    @staticmethod
    def ArgumentIsInstanceOf(index, clazz):
        return HookFilterData("argument_is_instance_of", arg_index=index, instance_of=clazz)

    @staticmethod
    def ResultIsInstanceOf(clazz):
        return HookFilterData("result_is_instance_of", instance_of=clazz)

    @staticmethod
    def ResultEqual(value):
        return HookFilterData("result_equal", object=value)

    @staticmethod
    def ResultNotEqual(value):
        return HookFilterData("result_not_equal", object=value)

    @staticmethod
    def Or(*filters):
        return HookFilterData("or", or_filters=filters)

    @staticmethod
    def Condition(condition, object=None):
        return HookFilterData("condition", mvel_expression=condition, object=object)


def hook_filters(*filters):
    if len(filters)==1 and isinstance(filters[0],(list,tuple)):
        filters = tuple(filters[0])
    def decorate(callback):
        callback.__hook_filters__ = list(filters)
        callback._hook_filters = filters
        return callback
    return decorate


class MethodHookParam:
    def __init__(self, method, target, args):
        self.method = method
        self.thisObject = target
        self.args = list(args)
        self.skip_original = False
        self._result = None

    def hasThrowable(self):
        return False

    def getThrowable(self):
        return None

    def getResultOrThrowable(self):
        if self.hasThrowable():
            raise self.getThrowable()
        return self.getResult()

    def getResult(self):
        return self._result

    def setResult(self, value):
        self._result = value
        self.skip_original = True

    @property
    def returnEarly(self):
        return self.skip_original

    @returnEarly.setter
    def returnEarly(self, value):
        self.skip_original = bool(value)

    def setObjectExtra(self, key, value):
        if not hasattr(self, "_extras"):
            self._extras = {}
        self._extras[key] = value

    def getObjectExtra(self, key):
        return getattr(self, "_extras", {}).get(key)


_SHARED_MEDIA_ARGS = (
    "android.content.Context", "long", "org.telegram.ui.Components.SharedMediaLayout$SharedMediaPreloader",
    "int", "java.util.ArrayList", "org.telegram.tgnet.TLRPC$ChatFull", "org.telegram.tgnet.TLRPC$UserFull",
    "int", "int", "org.telegram.ui.ActionBar.BaseFragment",
    "org.telegram.ui.Components.SharedMediaLayout$Delegate", "int", "org.telegram.ui.ActionBar.Theme$ResourcesProvider",
)
_COMPOSER_ARGS = ("android.app.Activity", "org.telegram.ui.Components.SizeNotifierFrameLayout",
                  "org.telegram.ui.ChatActivity", "boolean")
_RESOURCES = "org.telegram.ui.ActionBar.Theme$ResourcesProvider"
_BLUR_FACTORY = "org.telegram.ui.Components.blur3.BlurredBackgroundDrawableViewFactory"


UI_METHODS = {
    ("org.telegram.ui.Components.FragmentContextView", "<init>", ("android.content.Context", "org.telegram.ui.ActionBar.BaseFragment", "android.view.View", "boolean", "org.telegram.ui.ActionBar.Theme$ResourcesProvider", "boolean")): "playerCreated0",
    ("org.telegram.ui.Components.FragmentContextView", "<init>", ("android.content.Context", "org.telegram.ui.ActionBar.BaseFragment", "android.view.View", "boolean", "org.telegram.ui.ActionBar.Theme$ResourcesProvider")): "playerCreated1",
    ("org.telegram.ui.Components.FragmentContextView", "<init>", ("android.content.Context", "org.telegram.ui.ActionBar.BaseFragment", "boolean", "org.telegram.ui.ActionBar.Theme$ResourcesProvider")): "playerCreated2",
    ("org.telegram.ui.Components.FragmentContextView", "<init>", ("android.content.Context", "org.telegram.ui.ActionBar.BaseFragment", "boolean")): "playerCreated3",
    ("org.telegram.ui.Components.FragmentContextView", "checkPlayer", ("boolean",)): "contextPlayer",
    ("org.telegram.ui.Components.FragmentContextView", "dispatchDraw", ("android.graphics.Canvas",)): "playerFrame",
    ("org.telegram.ui.ActionBar.ActionBarLayout", "dispatchDraw", ("android.graphics.Canvas",)): "barFrame",
    ("org.telegram.ui.Components.BackupImageView", "onDraw", ("android.graphics.Canvas",)): "backupImageFrame",
    ("org.telegram.ui.Cells.DialogCell", "isOnline", ()): "dialogOnline",
    ("org.telegram.ui.Cells.DialogCell", "drawAvatarOverlays", ("android.graphics.Canvas",)): "dialogAvatar",
    ("org.telegram.ui.Cells.ChatMessageCell", "drawAvatarWithOnlineStatus", ("android.graphics.Canvas", "org.telegram.messenger.ImageReceiver", "int")): "chatAvatarStatus",
    ("org.telegram.ui.Cells.ChatMessageCell", "onProgressDownload", ("java.lang.String", "long", "long")): "downloadProgress",
    ("org.telegram.ui.Cells.ChatMessageCell", "createLoadingProgressLayout", ("long", "long")): "downloadLayout",
    ("org.telegram.ui.Components.ChatActivityEnterView", "setBotInfo", ("androidx.collection.LongSparseArray", "boolean")): "composerBotInfo",
    ("org.telegram.ui.Components.ChatActivityEnterView", "setDialogId", ("long", "int")): "composerDialog",
    ("org.telegram.ui.Components.ChatActivityEnterView", "openWebViewMenu", ()): "composerWebMenu",
    ("org.telegram.ui.Components.ChatActivityEnterView", "sendMessageInternal", ("boolean", "int", "int", "long", "boolean")): "composerSendShort",
    ("org.telegram.ui.Components.ChatActivityEnterView", "sendMessageInternal", ("boolean", "int", "int", "long", "boolean", "org.telegram.ui.Components.ChatActivityEnterView$SendMessageInternalParams")): "composerSendFull",
    ("org.telegram.messenger.UserObject", "getUserName", ("org.telegram.tgnet.TLRPC$User",)): "userDisplayName",
    ("org.telegram.messenger.MessagesController", "putUser", ("org.telegram.tgnet.TLRPC$User", "boolean")): "cacheUser",
    ("org.telegram.messenger.MessagesController", "putUser", ("org.telegram.tgnet.TLRPC$User", "boolean", "boolean")): "cacheUserForced",
    ("org.telegram.messenger.MessagesController", "putUsers", ("java.util.ArrayList", "boolean")): "cacheUsers",
    ("org.telegram.messenger.MessagesController", "putChat", ("org.telegram.tgnet.TLRPC$Chat", "boolean")): "cacheChat",
    ("org.telegram.messenger.MessagesController", "putChats", ("java.util.ArrayList", "boolean")): "cacheChats",
    ("org.telegram.ui.MainTabsActivity", "onResume", ()): "mainTabsResume",
    ("org.telegram.ui.Cells.UserCell", "update", ("int",)): "userCellRefresh",
    ("org.telegram.ui.Cells.UserCell2", "update", ("int",)): "secondUserCellRefresh",
    ("org.telegram.ui.Cells.GroupCreateUserCell", "update", ("int",)): "groupUserRefresh",
    ("org.telegram.ui.Cells.ManageChatUserCell", "update", ("int",)): "manageUserRefresh",
    ("org.telegram.ui.Cells.ProfileSearchCell", "buildLayout", ()): "profileSearchLayout",
    ("org.telegram.ui.Cells.ProfileSearchCell", "update", ("int",)): "profileSearchRefresh",
    ("org.telegram.ui.Cells.ShareDialogCell", "setDialog", ("long", "boolean", "java.lang.CharSequence")): "shareDialog",
    ("org.telegram.ui.Components.RecyclerListView", "dispatchDraw", ("android.graphics.Canvas",)): "recyclerCanvas",
    ("org.telegram.ui.Components.RecyclerListView", "drawChild", ("android.graphics.Canvas", "android.view.View", "long")): "recyclerChild",
    ("org.telegram.ui.Cells.TextDetailCell", "onMeasure", ("int", "int")): "detailMeasure",
    ("org.telegram.ui.Cells.TextDetailSettingsCell", "onMeasure", ("int", "int")): "settingsMeasure",
    ("org.telegram.ui.RightSlidingDialogContainer", "dispatchDraw", ("android.graphics.Canvas",)): "slidingCanvas",
    ("org.telegram.ui.Stories.DialogStoriesCell$StoryCell", "dispatchDraw", ("android.graphics.Canvas",)): "storyCellCanvas",
    ("org.telegram.ui.ProfileActivity$AvatarImageView", "onDraw", ("android.graphics.Canvas",)): "avatarCanvas",
    ("org.telegram.ui.ProfileActivity$ListAdapter", "onViewDetachedFromWindow", ("androidx.recyclerview.widget.RecyclerView$ViewHolder",)): "profileDetach",
    ("org.telegram.ui.ProfileActivity$ListAdapter", "isEnabled", ("androidx.recyclerview.widget.RecyclerView$ViewHolder",)): "profileRowEnabled",
    ("org.telegram.ui.LaunchActivity", "handleIntent", ("android.content.Intent", "boolean", "boolean", "boolean",
     "org.telegram.messenger.browser.Browser$Progress", "boolean", "boolean")): "publicTgIntent",
    ("org.telegram.messenger.browser.Browser", "openUrl", ("android.content.Context", "android.net.Uri",
     "boolean", "boolean", "boolean", "org.telegram.messenger.browser.Browser$Progress", "java.lang.String",
     "boolean", "boolean", "boolean")): "publicTgUrl",
    ("org.telegram.ui.Components.ChatActivityEnterView", "setReplyingMessageObject", ("org.telegram.messenger.MessageObject", "org.telegram.ui.ChatActivity$ReplyQuote", "org.telegram.messenger.MessageObject")): "composerReply",
    ("org.telegram.ui.Components.ChatActivityEnterView", "setReplyingMessageObject", ("org.telegram.messenger.MessageObject", "org.telegram.ui.ChatActivity$ReplyQuote")): "composerShortReply",
    ("org.telegram.ui.ProfileActivity", "updateProfileData", ("boolean",)): "profileData",
    ("org.telegram.ui.ProfileActivity", "onFragmentDestroy", ()): "profileDestroy",
    ("org.telegram.ui.Components.ChatAvatarContainer", "updateSubtitle", ()): "avatarSubtitle",
    ("org.telegram.ui.Components.ChatAvatarContainer", "updateSubtitle", ("boolean",)): "avatarSubtitleAnimated",
    ("org.telegram.ui.Components.ChatAvatarContainer", "setTitle", ("java.lang.CharSequence",)): "avatarTitle",
    ("org.telegram.ui.Components.ChatAvatarContainer", "setTitle", ("java.lang.CharSequence", "boolean", "boolean", "boolean", "boolean", "org.telegram.tgnet.TLRPC$EmojiStatus", "boolean")): "avatarFullTitle",
    ("org.telegram.ui.Cells.DialogCell", "update", ("int",)): "dialogUpdate",
    ("org.telegram.ui.Cells.DialogCell", "update", ("int", "boolean")): "dialogUpdateAnimated",
    ("org.telegram.ui.Cells.DialogCell", "buildLayout", ()): "dialogBuild",
    ("org.telegram.ui.Cells.ChatMessageCell", "measureTime", ("org.telegram.messenger.MessageObject",)): "cellMeasureTime",
    ("org.telegram.ui.Cells.ChatMessageCell", "setMessageObject", ("org.telegram.messenger.MessageObject", "org.telegram.messenger.MessageObject$GroupedMessages", "boolean", "boolean", "boolean")): "cellSetShort",
    ("org.telegram.ui.Cells.ChatMessageCell", "setMessageObject", ("org.telegram.messenger.MessageObject", "org.telegram.messenger.MessageObject$GroupedMessages", "boolean", "boolean", "boolean", "boolean")): "cellSetFull",
    ("org.telegram.ui.Components.TopicsTabsView", "fillVerticalTabs", ("java.util.ArrayList", "org.telegram.ui.Components.UniversalAdapter")): "topicVertical",
    ("org.telegram.ui.Components.TopicsTabsView", "fillHorizontalTabs", ("java.util.ArrayList", "org.telegram.ui.Components.UniversalAdapter")): "topicHorizontal",
    ("org.telegram.ui.Stories.PeerStoriesView", "createEnterView", ()): "storyEnter",
    ("org.telegram.ui.ActionBar.ThemeColors", "createColorKeysStringMap", ()): "themeKeyMap",
    ("org.telegram.ui.Components.EditTextBoldCursor", "setAllowDrawCursor", ("boolean",)): "cursorVisibility",
    ("org.telegram.ui.Components.EditTextBoldCursor", "onDraw", ("android.graphics.Canvas",)): "cursorCanvas",
    ("org.telegram.messenger.ChatObject", "areTabsEnabled", ("org.telegram.tgnet.TLRPC$Chat",)): "forumTabs",
    ("org.telegram.messenger.LocaleController", "formatDateOnline", ("long", "[Z")): "onlineDate",
    ("org.telegram.ui.ChatActivity", "hideActionMode", ()): "chatHideSelection",
    ("org.telegram.ui.ChatActivity", "updatePinnedMessageView", ("boolean",)): "chatPinnedUpdate",
    ("org.telegram.ui.ChatActivity", "addToSelectedMessages", ("org.telegram.messenger.MessageObject", "boolean", "boolean")): "chatSelect",
    ("org.telegram.ui.ChatActivity", "startMultiselect", ("int",)): "chatMultiselect",
    ("org.telegram.ui.DialogsActivity", "createView", ("android.content.Context",)): "dialogsCreate",
    ("org.telegram.ui.ActionBar.BaseFragment", "onResume", ()): "baseResume",
    ("org.telegram.ui.ActionBar.BaseFragment", "onFragmentCreate", ()): "baseCreate",
    ("org.telegram.ui.ChatActivity", "forwardMessages", ("java.util.ArrayList", "boolean", "boolean",
     "int", "long", "long", "long", "org.telegram.messenger.MessageSuggestionParams")): "chatForwardToSavedMessages",
    ("org.telegram.ui.ChatActivity", "forwardMessages", ("java.util.ArrayList", "boolean", "boolean",
     "boolean", "int", "long", "long", "org.telegram.messenger.MessageSuggestionParams")): "chatForwardMessages",
    ("org.telegram.ui.ProfileActivity", "processOnClickOrPress",
     ("int", "android.view.View", "float", "float")): "profileRowClick",
    ("org.telegram.ui.MessageSendPreview", "setItemOptions",
     ("org.telegram.ui.Components.ItemOptions",)): "sendPreviewOptions",
    ("org.telegram.ui.ProfileActivity$ListAdapter", "onBindViewHolder",
     ("androidx.recyclerview.widget.RecyclerView$ViewHolder", "int")): "profileBindRow",
    ("org.telegram.ui.ProfileActivity$ListAdapter", "getItemViewType",
     ("int",)): "profileRowType",
    ("org.telegram.ui.Cells.ChatMessageCell", "setMessageContent",
     ("org.telegram.messenger.MessageObject", "org.telegram.messenger.MessageObject$GroupedMessages", "boolean", "boolean", "boolean", "boolean")): "chatMessageContent",
    ("org.telegram.messenger.MessagesStorage", "calcUnreadCounters",
     ("boolean",)): "storageUnreadCounters",
    ("org.telegram.ui.ChatActivity", "fillActionModeMenu",
     ("android.view.Menu", "org.telegram.tgnet.TLRPC$EncryptedChat", "boolean", "boolean")): "textActionMenu",
    ("org.telegram.ui.ChatActivity", "fillActionModeMenu",
     ("android.view.Menu", "org.telegram.tgnet.TLRPC$EncryptedChat", "boolean", "boolean", "boolean", "boolean")): "textActionMenuFull",
    ("org.telegram.ui.Components.AudioPlayerAlert", "<init>",
     ("android.content.Context", _RESOURCES)): "audioAlertConstructed",
    ("org.telegram.ui.Components.ChatActivityEnterView", "<init>", _COMPOSER_ARGS): "composerConstructed",
    ("org.telegram.ui.Components.ChatActivityEnterView", "<init>",
     (*_COMPOSER_ARGS, _RESOURCES)): "composerThemedConstructed",
    ("org.telegram.ui.Components.SharedMediaLayout", "<init>", _SHARED_MEDIA_ARGS): "sharedMediaConstructed",
    ("org.telegram.ui.Components.SharedMediaLayout", "<init>",
     (*_SHARED_MEDIA_ARGS, _BLUR_FACTORY)): "sharedMediaGlassConstructed",
    ("org.telegram.ui.Components.SenderSelectPopup", "<init>",
     ("android.content.Context", "org.telegram.ui.ChatActivity", "org.telegram.messenger.MessagesController",
      "boolean", "org.telegram.tgnet.TLRPC$ChatFull", "org.telegram.tgnet.TLRPC$Peer",
      "org.telegram.tgnet.TLRPC$TL_channels_sendAsPeers",
      "org.telegram.ui.Components.SenderSelectPopup$OnSelectCallback", _RESOURCES)): "senderPopupConstructed",
    ("org.telegram.ui.Components.chat.layouts.ChatActivityActionsButtonsLayout", "<init>",
     ("android.content.Context", _RESOURCES,
      "org.telegram.ui.Components.blur3.drawable.color.BlurredBackgroundColorProvider",
      _BLUR_FACTORY)): "chatActionButtonsConstructed",
    ("org.telegram.ui.Components.MessagePreviewView", "<init>",
     ("android.content.Context", "org.telegram.ui.ChatActivity", _BLUR_FACTORY,
      "org.telegram.messenger.MessagePreviewParams", "org.telegram.tgnet.TLRPC$User", "org.telegram.tgnet.TLRPC$Chat",
      "int", "org.telegram.ui.Components.MessagePreviewView$ResourcesDelegate", "int", "boolean")): "messagePreviewConstructed",
    ("org.telegram.ui.bots.ChatAttachAlertBotWebViewLayout$WebViewSwipeContainer", "<init>",
     ("android.content.Context",)): "webSwipeConstructed",
    ("org.telegram.ui.Components.ReactionsContainerLayout", "setMessage", ("org.telegram.messenger.MessageObject", "org.telegram.tgnet.TLRPC$ChatFull", "boolean")): "reactionsMessage",
    ("org.telegram.ui.Components.Reactions.ReactionsLayoutInBubble", "setMessage", ("org.telegram.messenger.MessageObject", "boolean", "boolean", "org.telegram.ui.ActionBar.Theme$ResourcesProvider")): "reactionsBubble",
    ("org.telegram.ui.Components.chat.layouts.ChatActivityActionsButtonsLayout", "setForwardButtonOnClickListener", ("android.view.View$OnClickListener",)): "setForwardButtonListener",
    ("org.telegram.ui.Components.DeleteMessagesBottomSheet", "fillItems", ("java.util.ArrayList", "org.telegram.ui.Components.UniversalAdapter")): "deleteSheetItems",
    ("org.telegram.ui.Components.DeleteMessagesBottomSheet", "onClick", ("org.telegram.ui.Components.UItem", "android.view.View", "int", "float", "float")): "deleteSheetClick",
    ("org.telegram.ui.Components.ChatActivityEnterView", "updateSendAsButton", ()): "composerSendAsEmpty",
    ("org.telegram.ui.Components.ChatActivityEnterView", "updateSendAsButton", ("boolean",)): "composerSendAsAnimated",
    ("org.telegram.ui.Components.ChatActivityEnterView", "updateSendAsButton", ("boolean", "boolean")): "composerSendAs",
    ("org.telegram.ui.ChatActivity", "fillMessageMenu",
     ("org.telegram.messenger.MessageObject", "java.util.ArrayList", "java.util.ArrayList", "java.util.ArrayList")): "chatMessageMenu",
    ("org.telegram.ui.ChatActivity", "searchLinks", ("java.lang.CharSequence", "boolean")): "chatSearchLinks",
    ("org.telegram.ui.Components.EditTextCaption", "performMenuAction", ("int",)): "captionMenuAction",
    ("org.telegram.ui.Adapters.MentionsAdapter", "searchUsernameOrHashtag", ("java.lang.CharSequence", "int", "java.util.ArrayList", "boolean", "boolean")): "mentionSearch",
    ("org.telegram.ui.Delegates.MemberRequestsDelegate", "onItemClick", ("android.view.View", "int")): "memberRequestItemClick",
    ("org.telegram.ui.ChatActivity", "createView", ("android.content.Context",)): "chatCreateView",
    ("org.telegram.ui.ChatActivity", "openForward", ("boolean",)): "chatOpenForward",
    ("org.telegram.ui.ChatActivity", "showFieldPanelForReply", ("org.telegram.messenger.MessageObject",)): "chatReply",
    ("org.telegram.ui.ChatActivity", "processSelectedOption", ("int",)): "chatSelectedOption",
    ("org.telegram.ui.ChatActivity", "openSearchWithText", ("java.lang.String",)): "chatSearch",
    ("org.telegram.ui.ChatActivity", "isSwipeBackEnabled", ("android.view.MotionEvent",)): "chatSwipeBack",
    ("org.telegram.ui.ArticleViewer$WindowView", "handleTouchEvent", ("android.view.MotionEvent",)): "articleViewerTouch",
    ("org.telegram.ui.DialogsActivity", "onResume", ()): "dialogsResume",
    ("org.telegram.PhoneFormat.PhoneFormat", "format", ("java.lang.String",)): "profilePhoneFormat",
    ("org.telegram.ui.MainTabsActivity", "createView", ("android.content.Context",)): "mainTabsCreateView",
    ("org.telegram.ui.Cells.DialogCell", "setOpenBotButton", ("boolean",)): "dialogOpenBotButton",
    ("org.telegram.ui.Components.ItemOptions", "addIf", ("boolean", "int", "java.lang.CharSequence", "boolean", "java.lang.Runnable")): "itemAddRed",
    ("org.telegram.ui.Components.ItemOptions", "addIf", ("boolean", "int", "java.lang.CharSequence", "java.lang.Runnable")): "itemAddSimple",
    ("org.telegram.ui.Components.ItemOptions", "addIf", ("boolean", "int", "android.graphics.drawable.Drawable", "java.lang.CharSequence", "java.lang.Runnable")): "itemAddDrawable",
    ("org.telegram.ui.Components.ItemOptions", "show", ()): "itemOptionsShow",
    ("org.telegram.ui.Components.SuggestEmojiView", "fireUpdate", ()): "emojiFireUpdate",
    ("org.telegram.ui.Components.SuggestEmojiView", "update", ()): "emojiUpdate",
    ("org.telegram.ui.Components.SuggestEmojiView", "searchKeywords", ("java.lang.String",)): "emojiSearchKeywords",
    ("org.telegram.ui.Components.SuggestEmojiView", "searchAnimated", ("java.lang.String",)): "emojiSearchAnimated",
    ("org.telegram.ui.Components.AudioPlayerAlert", "onSubItemClick", ("int",)): "audioSubItemClick",
    ("org.telegram.ui.TopicsFragment$TouchHelperCallback", "getMovementFlags", ("androidx.recyclerview.widget.RecyclerView", "androidx.recyclerview.widget.RecyclerView$ViewHolder")): "topicMovementFlags",
    ("org.telegram.ui.ContentPreviewViewer", "dismissPopupWindow", ()): "dismissContentPreview",
    ("org.telegram.ui.ContentPreviewViewer$1", "run", ()): "gifPreviewMenu",
    ("org.telegram.messenger.NotificationsController", "playInChatSound", ()): "playInChatSound",
    ("org.telegram.messenger.AndroidUtilities", "openForView", ("org.telegram.messenger.MessageObject",
     "android.app.Activity", "org.telegram.ui.ActionBar.Theme$ResourcesProvider", "boolean")): "openMessageAttachment",
    ("org.telegram.messenger.MediaController", "cleanupPlayer", ("boolean", "boolean", "boolean", "boolean")): "mediaCleanup",
    ("org.telegram.ui.ActionBar.ActionBar", "setTitle", ("java.lang.CharSequence",)): "actionBarTitle",
    ("org.telegram.ui.ActionBar.ActionBarMenu", "onItemClick", ("int",)): "actionBarItemClick",
    ("org.telegram.ui.DialogsActivity", "createActionMode", ("java.lang.String",)): "dialogsActionMode",
    ("org.telegram.messenger.SendMessagesHelper", "sendMessage",
     ("org.telegram.messenger.SendMessagesHelper$SendMessageParams",)): "sendMessage",
    ("org.telegram.ui.Components.ChatActivityEnterView", "setCommand",
     ("org.telegram.messenger.MessageObject", "java.lang.String", "boolean", "boolean")): "composerCommand",
    ("org.telegram.ui.Components.ChatActivityEnterView", "checkSendButton", ("boolean",)): "composerSendButton",
    ("org.telegram.ui.Components.ChatActivityEnterView", "updateScheduleButton", ("boolean",)): "composerSchedule",
    ("org.telegram.ui.Components.ChatActivityEnterView", "updateBotButton", ("boolean",)): "composerBotButton",
    ("org.telegram.ui.Components.SharedMediaLayout", "setUserInfo", ("org.telegram.tgnet.TLRPC$UserFull",)): "mediaUserInfo",
    ("org.telegram.ui.Components.ReactionsContainerLayout", "setVisibleReactionsList",
     ("java.util.List", "boolean")): "visibleReactions",
    ("org.telegram.ui.DialogsActivity", "updateDialogsHint", ()): "dialogsHint",
    ("org.telegram.ui.DialogsActivity", "onFragmentDestroy", ()): "dialogsDestroy",
    ("org.telegram.ui.ChatActivity", "onFragmentDestroy", ()): "chatDestroy",
    ("org.telegram.ui.ChatActivity", "onResume", ()): "chatResume",
    ("org.telegram.ui.ProfileActivity", "updateRowsIds", ()): "profileRows",
    ("org.telegram.messenger.DownloadController", "hasUnviewedDownloads", ()): "hasUnviewedDownloads",
}
