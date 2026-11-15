package com.tulshe.app

import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.*
import org.junit.Rule
import org.junit.Test

class StudioUiTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    @Test fun fixtureSignInAndDraftSurviveActivityRecreation() {
        compose.onNodeWithText("Alice · Alpha Studio").performClick()
        compose.waitUntil(timeoutMillis = 15000) { compose.onAllNodesWithText("Creation prompt").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("Model: Auto").assertIsDisplayed()
        compose.onNodeWithText("Review creation").assertDoesNotExist()
        compose.onNodeWithTag("create-generation").assertIsNotEnabled()
        compose.onNodeWithText("Creation prompt").performTextInput("A private draft in Alpha")
        compose.onNodeWithTag("create-generation").assertIsEnabled()
        compose.activityRule.scenario.recreate()
        compose.waitUntil(timeoutMillis = 15000) { compose.onAllNodesWithText("A private draft in Alpha").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("A private draft in Alpha").assertIsDisplayed()
    }
}
