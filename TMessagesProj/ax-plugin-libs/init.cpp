#include <jni.h>
extern "C" jint ExteraHookJniOnLoad(JavaVM *);
extern "C" void ExteraHookJniOnUnload(JavaVM *);
extern "C" JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm,void *) {return ExteraHookJniOnLoad(vm);}
extern "C" JNIEXPORT void JNICALL JNI_OnUnload(JavaVM *vm,void *) {ExteraHookJniOnUnload(vm);}
