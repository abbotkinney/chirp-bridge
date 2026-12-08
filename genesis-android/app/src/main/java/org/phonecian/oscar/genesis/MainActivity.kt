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
            promptPassphrase("Create recovery file", onReady = { pass ->
                try {
                    pendingRecovery = vault.exportRecovery(pass)
                    pass.fill(0.toChar())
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
            })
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
        quest("02", "Prepare a way back home", "Export or restore Oscar using a passphrase-encrypted recovery file.", true)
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

    private fun promptPassphrase(title: String, onReady: (CharArray) -> Unit, onCancel: () -> Unit = {}) {
        val field = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = "At least 12 characters"
        }
        AlertDialog.Builder(this)
            .setTitle(title)
            .setMessage("This passphrase encrypts the recovery file. Keep it safe; it cannot be recovered for you.")
            .setView(field)
            .setNegativeButton("Cancel") { _, _ -> onCancel() }
            .setOnCancelListener { onCancel() }
            .setPositiveButton("Continue") { _, _ ->
                val pass = field.text.toString().toCharArray()
                if (pass.size < 12) {
                    Toast.makeText(this, "Use at least 12 characters.", Toast.LENGTH_LONG).show()
                    pass.fill(0.toChar())
                    onCancel()
                } else onReady(pass)
                field.text?.clear()
            }
            .show()
    }

    @Deprecated("Deprecated API retained for broad Android compatibility.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val uri = data?.data
        if (resultCode != RESULT_OK || uri == null) {
            pendingRecovery?.fill(0)
            pendingRecovery = null
            return
        }
        when (requestCode) {
            CREATE_RECOVERY -> {
                try {
                    val bytes = requireNotNull(pendingRecovery)
                    contentResolver.openOutputStream(uri, "w")!!.use { it.write(bytes) }
                    Toast.makeText(this, "Encrypted recovery file saved. Store the file and passphrase separately.", Toast.LENGTH_LONG).show()
                } catch (error: Exception) {
                    Toast.makeText(this, error.message ?: "Could not save recovery file.", Toast.LENGTH_LONG).show()
                } finally {
                    pendingRecovery?.fill(0)
                    pendingRecovery = null
                }
            }
            OPEN_RECOVERY -> {
                try {
                    val bytes = contentResolver.openInputStream(uri)!!.use { stream ->
                        val out = java.io.ByteArrayOutputStream()
                        val buffer = ByteArray(4096)
                        var total = 0
                        while (true) {
                            val count = stream.read(buffer)
                            if (count < 0) break
                            total += count
                            require(total <= 16384) { "Recovery file is too large." }
                            out.write(buffer, 0, count)
                        }
                        out.toByteArray()
                    }
                    promptPassphrase("Restore Oscar", onReady = { pass ->
                        try {
                            val birth = vault.restoreRecovery(bytes, pass)
                            status.text = "STATUS  ·  AWAKE / IDENTITY RESTORED"
                            status.setTextColor(0xFF8FE0B0.toInt())
                            identity.text = "Peer ID: ${birth.peerId}\nBorn: ${birth.createdAt}\n\nOriginal Genesis identity restored and verified."
                            identity.setTextColor(0xFFE7E1F6.toInt())
                            Toast.makeText(this, "Oscar is home. Identity verified.", Toast.LENGTH_LONG).show()
                        } catch (error: Exception) {
                            Toast.makeText(this, error.message ?: "Restore failed; existing identity was not replaced.", Toast.LENGTH_LONG).show()
                        } finally {
                            pass.fill(0.toChar())
                            bytes.fill(0)
                        }
                    }, onCancel = { bytes.fill(0) })
                } catch (error: Exception) {
                    Toast.makeText(this, error.message ?: "Could not read recovery file.", Toast.LENGTH_LONG).show()
                }
            }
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
