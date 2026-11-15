package com.tulshe.app
import com.tulshe.sdk.*
import org.junit.Assert.*
import org.junit.Test
import kotlinx.serialization.json.Json
class EditorRulesTest {
 private val image=Json{ignoreUnknownKeys=true}.decodeFromString<Asset>("""{"id":"image","workspace_id":"workspace_alpha","project_id":"p","filename":"test.png","mime_type":"image/png","size_bytes":100,"sha256":"abc","state":"ready"}""")
 private val clip=TimelineClip("image",0,3000,0,0)
 @Test fun stillImagesHaveDurationButNoMediaOffset(){assertNull(EditorRules.error(Timeline(clips=listOf(clip)),listOf(image)));assertNotNull(EditorRules.error(Timeline(clips=listOf(clip.copy(offset_ms=100))),listOf(image)))}
 @Test fun fadesCannotOverlap(){assertNotNull(EditorRules.error(Timeline(clips=listOf(clip.copy(fade_in_ms=2000,fade_out_ms=2000))),listOf(image)))}
 @Test fun captionsMustFitTimeline(){assertNotNull(EditorRules.error(Timeline(clips=listOf(clip),captions=listOf(TimelineCaption(0,4000,"Caption"))),listOf(image)))}
 @Test fun sourcesMustRemainAvailable(){assertNotNull(EditorRules.error(Timeline(clips=listOf(clip)),emptyList()))}
}
