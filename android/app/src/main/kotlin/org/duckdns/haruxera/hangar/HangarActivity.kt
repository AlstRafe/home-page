package org.duckdns.haruxera.hangar

import android.net.Uri
import com.google.androidbrowserhelper.trusted.LauncherActivity
import java.util.Locale

/**
 * Opens the sites in the phone's language: the first visit carries ?lang= (the site keeps it in its `lang`
 * cookie for every site on the host, homepage/i18n.py), so a Korean phone starts in Korean, not Japanese.
 */
class HangarActivity : LauncherActivity() {
    override fun getLaunchingUrl(): Uri = withLang(super.getLaunchingUrl(), Locale.getDefault())
}

/** The site's language for a phone language: ja / ko / en-GB / zh-TW; null leaves the choice to the site. */
fun siteLang(locale: Locale): String? = when (locale.language) {
    "ja" -> "ja"
    "ko" -> "ko"
    "en" -> "en-GB"
    "zh" -> "zh-TW" // Traditional Chinese for every Chinese phone (the owner's choice: no zh-CN)
    else -> null
}

/** [url] with ?lang= for [locale], unless it already names a language or the phone's is not one the sites have. */
fun withLang(url: Uri, locale: Locale): Uri {
    val lang = siteLang(locale) ?: return url
    if (url.getQueryParameter("lang") != null) return url
    return url.buildUpon().appendQueryParameter("lang", lang).build()
}
