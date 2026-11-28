package com.zohar.jarvis.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.zohar.jarvis.R

object Hud {
    val Bg = Color(0xFF04070A)
    val Cyan = Color(0xFF35E0FF)
    val CyanDim = Color(0xFF1A6F82)
    val Hair = Color(0x6635E0FF)
    val Text = Color(0xFFCFF6FF)
    val TextDim = Color(0xFF6FA7B5)
    val Amber = Color(0xFFFFB347)
    val Red = Color(0xFFFF4D5E)

    val Rajdhani = FontFamily(
        Font(R.font.rajdhani_medium, FontWeight.Medium),
        Font(R.font.rajdhani_semibold, FontWeight.SemiBold),
        Font(R.font.rajdhani_bold, FontWeight.Bold),
    )
    val Chakra = FontFamily(
        Font(R.font.chakra_regular, FontWeight.Normal),
        Font(R.font.chakra_medium, FontWeight.Medium),
        Font(R.font.chakra_semibold, FontWeight.SemiBold),
    )

    val Title = TextStyle(fontFamily = Rajdhani, fontWeight = FontWeight.Bold, fontSize = 30.sp, letterSpacing = 4.sp, color = Cyan)
    val Big = TextStyle(fontFamily = Rajdhani, fontWeight = FontWeight.Bold, fontSize = 84.sp, letterSpacing = 6.sp, color = Cyan)
    val Body = TextStyle(fontFamily = Rajdhani, fontWeight = FontWeight.Medium, fontSize = 18.sp, color = Text)
    val Label = TextStyle(fontFamily = Chakra, fontWeight = FontWeight.Medium, fontSize = 12.sp, letterSpacing = 3.sp, color = TextDim)
    val Button = TextStyle(fontFamily = Chakra, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, letterSpacing = 3.sp, color = Cyan)
}

@Composable
fun JarvisTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Hud.Cyan, onPrimary = Hud.Bg, background = Hud.Bg, onBackground = Hud.Text,
            surface = Hud.Bg, onSurface = Hud.Text, secondary = Hud.CyanDim, error = Hud.Red,
        ),
        typography = Typography(bodyLarge = Hud.Body, bodyMedium = Hud.Body, titleLarge = Hud.Title),
        content = content,
    )
}
