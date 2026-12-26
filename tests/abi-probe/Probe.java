package xyz.mufanc.atv.abiprobe;

import android.app.Instrumentation;
import android.os.Bundle;
import android.os.Process;

public class Probe extends Instrumentation {
    static native int bits();

    @Override
    public void onCreate(Bundle args) {
        System.loadLibrary("abiprobe");

        int nativeBits = bits();
        int processBits = Process.is64Bit() ? 64 : 32;
        int expected = Integer.parseInt(args.getString("bits"));

        Bundle result = new Bundle();
        result.putString("abi", "jni=" + nativeBits + " process=" + processBits + " pid=" + Process.myPid());

        finish(nativeBits == expected && processBits == expected ? -1 : 0, result);
    }
}
