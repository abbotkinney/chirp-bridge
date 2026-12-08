package org.phonecian.oscar.genesis

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import java.time.Instant
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Local, fail-closed Genesis identity vault. No network or account access. */
class GenesisVault(context: Context) {
    private val prefs = context.getSharedPreferences("oscar_genesis_v1", Context.MODE_PRIVATE)
    private val keyStore = java.security.KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    data class Birth(val peerId: String, val createdAt: String, val genesisJson: String, val alreadyExisted: Boolean)

    @Synchronized
    fun wake(): Birth {
        val existing = prefs.getString(KEY_PEER_ID, null)
        if (existing != null) return loadAndVerify(existing)

        val fragments = listOf(KEY_PUBLIC, KEY_CREATED, KEY_IV, KEY_CIPHER, KEY_GENESIS, KEY_SIGNATURE)
        check(fragments.none { prefs.contains(it) }) {
            "Oscar's identity store is incomplete. Recovery is required; refusing to replace it."
        }

        val pair = KeyPairGenerator.getInstance("Ed25519").generateKeyPair()
        val publicBytes = pair.public.encoded
        val publicText = b64(publicBytes)
        val peerId = sha256Hex(publicBytes)
        val createdAt = Instant.now().toString()
        val canonical = canonicalBirth(peerId, publicText, createdAt)
        val signature = Signature.getInstance("Ed25519").run {
            initSign(pair.private)
            update(canonical.toByteArray(StandardCharsets.UTF_8))
            sign()
        }
        val encrypted = encrypt(pair.private.encoded)
        val genesis = JSONObject()
            .put("schema", 1)
            .put("event", "genesis")
            .put("peer_id", peerId)
            .put("public_key", publicText)
            .put("created_at", createdAt)
            .put("parent", JSONObject.NULL)
            .put("signature", b64(signature))
            .toString()

        val saved = prefs.edit()
            .putString(KEY_PEER_ID, peerId)
            .putString(KEY_PUBLIC, publicText)
            .putString(KEY_CREATED, createdAt)
            .putString(KEY_IV, b64(encrypted.first))
            .putString(KEY_CIPHER, b64(encrypted.second))
            .putString(KEY_GENESIS, genesis)
            .putString(KEY_SIGNATURE, b64(signature))
            .commit()
        check(saved) { "Could not persist Oscar's Genesis record." }
        return Birth(peerId, createdAt, genesis, false)
    }

    private fun loadAndVerify(peerId: String): Birth {
        val publicText = requireNotNull(prefs.getString(KEY_PUBLIC, null))
        val createdAt = requireNotNull(prefs.getString(KEY_CREATED, null))
        val genesis = requireNotNull(prefs.getString(KEY_GENESIS, null))
        val savedSignature = decode(requireNotNull(prefs.getString(KEY_SIGNATURE, null)))
        val privateBytes = decrypt(
            decode(requireNotNull(prefs.getString(KEY_IV, null))),
            decode(requireNotNull(prefs.getString(KEY_CIPHER, null)))
        )
        val publicBytes = decode(publicText)
        check(sha256Hex(publicBytes) == peerId) { "Identity fingerprint mismatch." }

        val canonical = canonicalBirth(peerId, publicText, createdAt)
        val privateKey = KeyFactory.getInstance("Ed25519").generatePrivate(PKCS8EncodedKeySpec(privateBytes))
        val publicKey = KeyFactory.getInstance("Ed25519").generatePublic(X509EncodedKeySpec(publicBytes))

        val privateCheck = Signature.getInstance("Ed25519").run {
            initSign(privateKey)
            update(canonical.toByteArray(StandardCharsets.UTF_8))
            sign()
        }
        check(MessageDigest.isEqual(privateCheck, savedSignature)) {
            "Private identity does not match the saved Genesis signature."
        }
        val publicCheck = Signature.getInstance("Ed25519").run {
            initVerify(publicKey)
            update(canonical.toByteArray(StandardCharsets.UTF_8))
            verify(savedSignature)
        }
        check(publicCheck) { "Genesis signature verification failed." }

        val record = JSONObject(genesis)
        check(
            record.getString("event") == "genesis" &&
            record.getString("peer_id") == peerId &&
            record.getString("public_key") == publicText &&
            record.getString("created_at") == createdAt &&
            record.getString("signature") == b64(savedSignature) &&
            record.isNull("parent")
        ) { "Genesis record does not match the verified identity." }
        return Birth(peerId, createdAt, genesis, true)
    }

    private fun encrypt(plain: ByteArray): Pair<ByteArray, ByteArray> {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateAesKey())
        return cipher.iv to cipher.doFinal(plain)
    }

    private fun decrypt(iv: ByteArray, ciphertext: ByteArray): ByteArray {
        val key = requireNotNull(keyStore.getKey(ANDROID_KEY_ALIAS, null) as? SecretKey) {
            "Android Keystore key is missing; recovery is required."
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, iv))
        return cipher.doFinal(ciphertext)
    }

    private fun getOrCreateAesKey(): SecretKey {
        (keyStore.getKey(ANDROID_KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                ANDROID_KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    private fun canonicalBirth(peerId: String, publicKey: String, createdAt: String): String =
        """{"schema":1,"event":"genesis","peer_id":"$peerId","public_key":"$publicKey","created_at":"$createdAt","parent":null}"""

    private fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun b64(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)
    private fun decode(value: String): ByteArray = Base64.decode(value, Base64.NO_WRAP)

    companion object {
        private const val ANDROID_KEY_ALIAS = "phonecian.oscar.genesis.aes.v1"
        private const val KEY_PEER_ID = "peer_id"
        private const val KEY_PUBLIC = "public_key"
        private const val KEY_CREATED = "created_at"
        private const val KEY_IV = "private_iv"
        private const val KEY_CIPHER = "private_ciphertext"
        private const val KEY_GENESIS = "genesis_json"
        private const val KEY_SIGNATURE = "genesis_signature"
    }
}
