#include <jni.h>

JNIEXPORT jint JNICALL Java_xyz_mufanc_atv_abiprobe_Probe_bits(JNIEnv *env, jclass cls) {
    return sizeof(void *) * 8;
}
