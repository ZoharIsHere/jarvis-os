package com.zohar.jarvis

import android.app.Application
import com.zohar.jarvis.util.Notifier

class JarvisApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Notifier.createChannels(this)
    }
}
