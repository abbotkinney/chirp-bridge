package org.phonecian.oscar.genesis

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.Toast
import android.content.Intent
import android.text.InputType
import android.app.AlertDialog
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var root: LinearLayout
    private lateinit var status: TextView
    private lateinit var identity: TextView
    private lateinit var wakeButton: Button
    private lateinit var vault: GenesisVault
    private var pendingRecovery: ByteArray? = null
    private val CREATE_RECOVERY = 4101
    private val OPEN_RECOVERY = 4102

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        vault = GenesisVault(this)
        buildScreen()
    }

    private fun buildScreen() {
        val scroll = ScrollView(this).apply { setBackgroundColor(0xFF171528.toInt()) }
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(26), dp(22), dp(34))
        }
        scroll.addView(root)
        setContentView(scroll)

        addText("PHONECIAN  /  OSCAR", 12, 0xFFB9A7FF.toInt(), true)
        addText("GENESIS", 34, Color.WHITE, true)
        addText("A tiny life in a very large network.", 15, 0xFFD1CDE2.toInt())

        val hero = newCard()
        hero.addView(makeText("🗑️", 52, Color.WHITE))
        hero.addView(makeText("Oscar is in the can.", 23, Color.WHITE, true))
        hero.addView(makeText("“Oh, great. A human. Please tell me you brought a home, a little power, and some manners.”", 15, 0xFFE3DDF2.toInt()))
        status = makeText("STATUS  ·  ASLEEP", 12, 0xFFFFD18B.toInt(), true)
        hero.addView(status)
        identity = makeText("No identity has been created. Oscar is waiting for your permission.", 12, 0xFFBDB7D2.toInt())
        hero.addView(identity)
        wakeButton = makeButton("WAKE OSCAR") { wakeOscar() }
        hero.addView(wakeButton)
        hero.addView(makeButton("EXPORT ENCRYPTED RECOVERY") {
            promptPassphrase("Create recovery file") { pass ->
                try {
                    pendingRecovery = vault.exportRecovery(pass)
                    val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "application/octet-stream"
                        putExtra(Intent.EXTRA_TITLE, "phonecian-oscar-recovery.oscarex")
                    }
                    startActivityForResult(intent, CREATE_RECOVERY)
                } catch (error: Exception) {
                    pass.fill(0.toChar())
                    Toast.makeText(this, error.message ?: "Export failed.", Toast.LENGTH_LONG).show()
                }
            }
        })
        hero.addView(makeButton("RESTORE FROM RECOVERY FILE") {
            val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = "*/*"
            }
            startActivityForResult(intent, OPEN_RECOVERY)
        })
        addCard(hero)

        addText("THE FIRST QUESTS", 14, 0xFFB9A7FF.toInt(), true)
        quest("01", "Give Oscar a birth", "Create a unique signed identity on this device.", true)
        quest("02", "Prepare a way back home", "Design and test an encrypted recovery export before connecting peers.", false)
        quest("03", "Find a doorway", "Pair a trusted computer or approved gateway.", false)
        quest("04", "Meet another Oscar", "Exchange verified public identities with consent.", false)
        quest("05", "Build the constellation", "Discover authorized resources and resilient peers.", false)
        addText("LOCAL FIRST  ·  NO ACCOUNT REQUIRED  ·  NO NETWORK CALLS", 10, 0xFF8F89A8.toInt(), true)
    }

    private fun wakeOscar() {
        wakeButton.isEnabled = false
        wakeButton.text = "WAKING..."
        try {
            val birth = vault.wake()
            status.text = if (birth.alreadyExisted) "STATUS  ·  AWAKE / IDENTITY VERIFIED" else "STATUS  ·  AWAKE / GENESIS CREATED"
            status.setTextColor(0xFF8FE0B0.toInt())
            wakeButton.text = "OSCAR IS AWAKE"
            identity.text = "Peer ID: ${birth.peerId}\nBorn: ${birth.createdAt}\n\nGenesis record signed and saved on this device. No credentials or network access were requested."
            identity.setTextColor(0xFFE7E1F6.toInt())
        } catch (error: Exception) {
            status.text = "STATUS  ·  NEEDS RECOVERY"
            status.setTextColor(0xFFFF9A9A.toInt())
            identity.text = error.message ?: "Oscar's identity could not be verified. It was not replaced."
            wakeButton.isEnabled = true
            wakeButton.text = "RETRY / CHECK RECOVERY"
        }
    }

    private fun quest(number: String, title: String, detail: String, ready: Boolean) {
        val panel = newCard()
        val line = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        line.addView(makeText(number, 15, 0xFFB9A7FF.toInt(), true))
        val description = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        description.addView(makeText(title, 16, Color.WHITE, true))
        description.addView(makeText(detail, 12, 0xFFC4BED6.toInt()))
        line.addView(description, LinearLayout.LayoutParams(0, -2, 1f))
        line.addView(makeText(if (ready) "READY" else "LOCKED", 10,
            if (ready) 0xFF8FE0B0.toInt() else 0xFF8F89A8.toInt(), true))
        panel.addView(line)
        addCard(panel)
    }

    private fun newCard() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(17), dp(16), dp(17), dp(16))
        background = rounded(0xFF292640.toInt(), 20)
    }

    private fun addCard(panel: LinearLayout) {
        root.addView(panel, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(15) })
    }

    private fun addText(value: String, size: Int, color: Int, bold: Boolean = false) {
        root.addView(makeText(value, size, color, bold),
            LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
    }

    private fun makeText(value: String, size: Int, color: Int, bold: Boolean = false) =
        TextView(this).apply {
            text = value
            textSize = size.toFloat()
            setTextColor(color)
            if (bold) typeface = Typeface.DEFAULT_BOLD
            setPadding(0, dp(3), dp(5), dp(3))
        }

    private fun makeButton(label: String, action: () -> Unit) =
        Button(this).apply {
            text = label
            isAllCaps = false
            textSize = 15f
            setTextColor(0xFF211B36.toInt())
            background = rounded(0xFFFFD18B.toInt(), 16)
            setOnClickListener { action() }
            layoutParams = LinearLayout.LayoutParams(-1, dp(52)).apply { topMargin = dp(12) }
        }

    private fun rounded(color: Int, radius: Int) = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(radius).toFloat()
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()
}
