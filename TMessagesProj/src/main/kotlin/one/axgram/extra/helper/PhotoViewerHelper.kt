package one.axgram.extra.helper

import org.telegram.messenger.MessageObject
import one.axgram.core.AxCoreConfig

object PhotoViewerHelper {
    @JvmStatic
    fun gifAsVideo(msg: MessageObject?): Boolean =
        msg != null && msg.isNewGif && AxCoreConfig.takeGIFasVideo.Bool()
}
