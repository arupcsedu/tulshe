package com.tulshe.app

import android.content.Intent
import android.net.Uri
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.*
import org.junit.*

class StudioUiTest {
 @get:Rule val compose=createEmptyComposeRule()
 private lateinit var scenario:ActivityScenario<MainActivity>
 private val context get()=ApplicationProvider.getApplicationContext<android.content.Context>()
 @Before fun start(){val vault=SecureVault(context);vault.put("session",null);vault.put("pending_push",null);for(user in listOf("user_alice","user_bob","user_viewer"))for(workspace in listOf("workspace_alpha","workspace_beta")){vault.put("draft:$user:$workspace",null);vault.put("pending:$user:$workspace",null)};PushPreferences.session(context,null,"");scenario=ActivityScenario.launch(MainActivity::class.java)}
 @After fun close(){scenario.close()}
 private fun login(label:String="Alice · Alpha Studio"){compose.waitUntil(20000){compose.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty()};compose.onNodeWithText(label).performClick();compose.waitUntil(20000){compose.onAllNodesWithText("Creation prompt").fetchSemanticsNodes().isNotEmpty()}}
 private fun scrollCreate(text:String){compose.onNodeWithTag("create-list").performScrollToNode(hasText(text))}
 private fun account(){compose.onNodeWithTag("nav-account").performClick();compose.waitUntil(15000){compose.onAllNodesWithTag("account-list").fetchSemanticsNodes().isNotEmpty()}}
 private fun logout(){account();compose.onNodeWithTag("account-list").performScrollToNode(hasText("Sign out"));compose.onNodeWithText("Sign out").performClick();compose.waitUntil(15000){compose.onAllNodesWithText("Alice · Alpha Studio").fetchSemanticsNodes().isNotEmpty()}}
 @Test fun fixtureSignInAndDraftSurviveActivityRecreation(){login();compose.onNodeWithText("Review creation").assertDoesNotExist();scrollCreate("Creation prompt");compose.onNodeWithText("Creation prompt").performTextInput("A private draft in Alpha");scenario.recreate();compose.waitUntil(20000){compose.onAllNodesWithText("A private draft in Alpha").fetchSemanticsNodes().isNotEmpty()};compose.onNodeWithText("A private draft in Alpha").assertExists()}
 @Test fun logoutMasksDraftAndAnotherAccountCannotRestoreIt(){login();scrollCreate("Creation prompt");compose.onNodeWithText("Creation prompt").performTextInput("Alice private notification draft");logout();compose.onNodeWithText("Alice private notification draft").assertDoesNotExist();login("Bob · Beta Studio");scrollCreate("Creation prompt");compose.onNodeWithText("Alice private notification draft").assertDoesNotExist()}
 @Test fun viewerCannotGenerate(){login("Viewer · Alpha Studio");scrollCreate("Creation prompt");compose.onNodeWithText("Creation prompt").performTextInput("A viewer draft");compose.onNodeWithTag("create-list").performScrollToNode(hasTestTag("create-generation"));compose.onNodeWithTag("create-generation").assertIsNotEnabled()}
 @Test fun unqualifiedNotificationsRemainDisabledWithoutPermissionPrompt(){login();account();compose.onNodeWithTag("account-list").performScrollToNode(hasTestTag("job-notifications-toggle"));compose.onNodeWithTag("job-notifications-toggle").assertIsNotEnabled();Assert.assertFalse(BuildConfig.PUSH_ENABLED);val manager=context.getSystemService(android.app.NotificationManager::class.java);Assert.assertEquals(0,manager.activeNotifications.size)}
 @Test fun notificationForDifferentAccountIsRejected(){login();val intent=Intent(context,MainActivity::class.java).setAction(Intent.ACTION_VIEW).setData(Uri.parse("tulshe://job/job_unknown?workspace_id=workspace_beta&expected_user_id=user_bob")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP);context.startActivity(intent);compose.waitUntil(15000){compose.onAllNodesWithText("This notification is unavailable for the signed-in account.").fetchSemanticsNodes().isNotEmpty()};compose.onNodeWithText("This notification is unavailable for the signed-in account.").assertIsDisplayed()}
}
