package example.reader

// Synthetic Kotlin fixture: reads a notification title aloud through a TTS interface.
interface Speaker { fun speak(text: String) }

class SampleListenerService(private val speaker: Speaker) {
    fun onNotification(title: String) {
        if (title.isNotBlank()) speaker.speak(title)
    }
}
