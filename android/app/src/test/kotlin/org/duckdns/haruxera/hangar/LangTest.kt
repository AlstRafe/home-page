package org.duckdns.haruxera.hangar

import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LangTest {
    @Test
    fun everyLanguageTheSitesHave() {
        assertEquals("ja", siteLang(Locale.JAPAN))
        assertEquals("ko", siteLang(Locale.KOREA))
        assertEquals("en-GB", siteLang(Locale.US))
        assertEquals("en-GB", siteLang(Locale.UK))
        assertEquals("zh-TW", siteLang(Locale.TAIWAN))
        assertEquals("zh-TW", siteLang(Locale.SIMPLIFIED_CHINESE))
        assertNull(siteLang(Locale.FRANCE))
    }
}
