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

/**
 * Local, fail-closed Genesis identity vault.
 *
 * Key encoding and canonical JSON deliberately match oscar/prudence.py:
 * raw 32-byte Ed25519 public keys, SHA-256(raw public key) peer IDs,
 * raw 32-byte private seeds, standard Base64, sorted compact JSON.
 */
class GenesisVault(context: Context) {
    private val prefs = context.getSharedPreferences("oscar_genesis_v1", Context.MODE_PRIVATE)
    private fun loadKeyStore() = java.security.KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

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
        val publicRaw = pair.public.encoded.takeLast(RAW_KEY_BYTES).toByteArray()
        val privateRaw = pair.private.encoded.takeLast(RAW_KEY_BYTES).toByteArray()
        check(publicRaw.size == RAW_KEY_BYTES && privateRaw.size == RAW_KEY_BYTES) {
            "Unexpected Ed25519 key encoding; refusing to create an incompatible identity."
        }

        val publicText = b64(publicRaw)
        val peerId = sha256Hex(publicRaw)
        val createdAt = Instant.now().toString()
        val canonical = canonicalBirth(peerId, publicText, createdAt)
        val signature = Signature.getInstance("Ed25519").run {
            initSign(pair.private)
            update(canonical.toByteArray(StandardCharsets.UTF_8))
            sign()
        }
        val encrypted = encrypt(privateRaw)
        val genesis = JSONObject()
            .put("schema", 1)
            .put("event", "genesis")
            .put("algorithm", "Ed25519")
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
        val privateRaw = decrypt(
            decode(requireNotNull(prefs.getString(KEY_IV, null))),
            decode(requireNotNull(prefs.getString(KEY_CIPHER, null)))
        )
        try {
        val publicRaw = decode(publicText)
        check(publicRaw.size == RAW_KEY_BYTES && privateRaw.size == RAW_KEY_BYTES) {
            "Stored Ed25519 key length is invalid."
        }
        check(sha256Hex(publicRaw) == peerId) { "Identity fingerprint mismatch." }

        val canonical = canonicalBirth(peerId, publicText, createdAt)
        val privateKey = KeyFactory.getInstance("Ed25519")
            .generatePrivate(PKCS8EncodedKeySpec(PKCS8_PREFIX + privateRaw))
        val publicKey = KeyFactory.getInstance("Ed25519")
            .generatePublic(X509EncodedKeySpec(X509_PREFIX + publicRaw))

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
            record.getInt("schema") == 1 &&
            record.getString("event") == "genesis" &&
            record.getString("algorithm") == "Ed25519" &&
            record.getString("peer_id") == peerId &&
            record.getString("public_key") == publicText &&
            record.getString("created_at") == createdAt &&
            record.getString("signature") == b64(savedSignature) &&
            record.isNull("parent")
        ) { "Genesis record does not match the verified identity." }
        return Birth(peerId, createdAt, genesis, true)
        } finally {
            privateRaw.fill(0)
        }
    }

    /**
     * Create a portable, passphrase-encrypted recovery package.
     * The package contains the Ed25519 seed and signed Genesis record only;
     * it never contains the Android Keystore wrapping key.
     */
    @Synchronized
    fun exportRecovery(passphrase: CharArray): ByteArray {
        require(passphrase.size >= 12) { "Use a recovery passphrase of at least 12 characters." }
        val peerId = requireNotNull(prefs.getString(KEY_PEER_ID, null)) {
            "Wake Oscar before creating a recovery file."
        }
        loadAndVerify(peerId)
        val seed = decrypt(
            decode(requireNotNull(prefs.getString(KEY_IV, null))),
            decode(requireNotNull(prefs.getString(KEY_CIPHER, null)))
        )
        val payload = JSONObject()
            .put("schema", RECOVERY_SCHEMA)
            .put("private_seed", b64(seed))
            .put("genesis_json", requireNotNull(prefs.getString(KEY_GENESIS, null)))
            .toString()
            .toByteArray(StandardCharsets.UTF_8)
        val salt = ByteArray(16).also { java.security.SecureRandom().nextBytes(it) }
        val key = recoveryKey(passphrase, salt)
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init( Cipher.ENCRYPT_MODE, javax.crypto.spec.SecretKeySpec(key, "AES"),
                GCMParameterSpec(128, ByteArray(12).also { java.security.SecureRandom().nextBytes(it) }) )
            cipher.updateAAD(RECOVERY_MAGIC)
            val encrypted = cipher.doFinal(payload)
            return RECOVERY_MAGIC + salt + cipher.iv + encrypted
        } finally {
            seed.fill(0)
            payload.fill(0)
            key.fill(0)
        }
    }

    /**
     * Restore only into an empty vault. All cryptographic and record checks
     * complete before any persistent state is written.
     */
    @Synchronized
    fun restoreRecovery(packageBytes: ByteArray, passphrase: CharArray): Birth {
        val existingKeys = listOf(KEY_PEER_ID, KEY_PUBLIC, KEY_CREATED, KEY_IV, KEY_CIPHER, KEY_GENESIS, KEY_SIGNATURE)
        require(existingKeys.none { prefs.contains(it) }) {
            "This device already has Oscar identity data. Refusing to overwrite or repair it automatically."
        }
        require(passphrase.size >= 12) { "Recovery passphrase is too short." }
        require(packageBytes.size in RECOVERY_MIN_BYTES..RECOVERY_MAX_BYTES) { "Recovery file size is invalid." }
        require(packageBytes.copyOfRange(0, RECOVERY_MAGIC.size).contentEquals(RECOVERY_MAGIC)) {
            "This is not a Phonecian Oscar recovery file."
        }
        val saltStart = RECOVERY_MAGIC.size
        val salt = packageBytes.copyOfRange(saltStart, saltStart + 16)
        val iv = packageBytes.copyOfRange(saltStart + 16, saltStart + 28)
        val ciphertext = packageBytes.copyOfRange(saltStart + 28, packageBytes.size)
        val recoveryKeyBytes = recoveryKey(passphrase, salt)
        val payloadBytes = try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, javax.crypto.spec.SecretKeySpec(recoveryKeyBytes, "AES"), GCMParameterSpec(128, iv))
            cipher.updateAAD(RECOVERY_MAGIC)
            cipher.doFinal(ciphertext)
        } finally {
            recoveryKeyBytes.fill(0)
        }
        val payload = try {
            JSONObject(String(payloadBytes, StandardCharsets.UTF_8))
        } finally {
            payloadBytes.fill(0)
        }
        require(payload.getInt("schema") == RECOVERY_SCHEMA) { "Unsupported recovery file version." }
        val seed = decode(payload.getString("private_seed"))
        try {
        require(seed.size == RAW_KEY_BYTES) { "Recovery identity seed has an invalid length." }
        val genesis = payload.getString("genesis_json")
        val record = JSONObject(genesis)
        val peerId = record.getString("peer_id")
        val publicText = record.getString("public_key")
        val createdAt = record.getString("created_at")
        val signature = decode(record.getString("signature"))
        val publicRaw = decode(publicText)
        require(record.getInt("schema") == 1 && record.getString("event") == "genesis" &&
            record.getString("algorithm") == "Ed25519" && record.isNull("parent")) {
            "Recovery Genesis record has unsupported fields."
        }
        require(publicRaw.size == RAW_KEY_BYTES && sha256Hex(publicRaw) == peerId) {
            "Recovery identity fingerprint is invalid."
        }
        val privateKey = KeyFactory.getInstance("Ed25519")
            .generatePrivate(PKCS8EncodedKeySpec(PKCS8_PREFIX + seed))
        val publicKey = KeyFactory.getInstance("Ed25519")
            .generatePublic(X509EncodedKeySpec(X509_PREFIX + publicRaw))
        val canonical = canonicalBirth(peerId, publicText, createdAt)
        val privateCheck = Signature.getInstance("Ed25519").run {
            initSign(privateKey); update(canonical.toByteArray(StandardCharsets.UTF_8)); sign()
        }
        require(MessageDigest.isEqual(privateCheck, signature)) { "Recovery private key does not match the Genesis record." }
        val valid = Signature.getInstance("Ed25519").run {
            initVerify(publicKey); update(canonical.toByteArray(StandardCharsets.UTF_8)); verify(signature)
        }
        require(valid) { "Recovery Genesis signature is invalid." }

        val encrypted = encrypt(seed)
        val saved = prefs.edit()
            .putString(KEY_PEER_ID, peerId)
            .putString(KEY_PUBLIC, publicText)
            .putString(KEY_CREATED, createdAt)
            .putString(KEY_IV, b64(encrypted.first))
            .putString(KEY_CIPHER, b64(encrypted.second))
            .putString(KEY_GENESIS, genesis)
            .putString(KEY_SIGNATURE, b64(signature))
            .commit()
        check(saved) { "Could not persist restored identity." }
        return loadAndVerify(peerId)
        } finally {
            seed.fill(0)
        }
    }

    private fun recoveryKey(passphrase: CharArray, salt: ByteArray): ByteArray {
        val spec = javax.crypto.spec.PBEKeySpec(passphrase, salt, RECOVERY_KDF_ITERATIONS, 256)
        return try {
            javax.crypto.SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                .generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    private fun encrypt(plain: ByteArray): Pair<ByteArray, ByteArray> {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateAesKey())
        return cipher.iv to cipher.doFinal(plain)
    }

    private fun decrypt(iv: ByteArray, ciphertext: ByteArray): ByteArray {
        val key = requireNotNull(loadKeyStore().getKey(ANDROID_KEY_ALIAS, null) as? SecretKey) {
            "Android Keystore key is missing; recovery is required."
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, iv))
        return cipher.doFinal(ciphertext)
    }

    private fun getOrCreateAesKey(): SecretKey {
        (loadKeyStore().getKey(ANDROID_KEY_ALIAS, null) as? SecretKey)?.let { return it }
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

    // Match Python json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False).
    private fun canonicalBirth(peerId: String, publicKey: String, createdAt: String): String =
        """{"created_at":"$createdAt","event":"genesis","parent":null,"peer_id":"$peerId","public_key":"$publicKey","schema":1}"""

    private fun sha256Hex(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun b64(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)
    private fun decode(value: String): ByteArray = Base64.decode(value, Base64.NO_WRAP)

    companion object {
        private const val RAW_KEY_BYTES = 32
        private val RECOVERY_MAGIC = "OSCAREX1".toByteArray(StandardCharsets.US_ASCII)
        private const val RECOVERY_SCHEMA = 1
        private const val RECOVERY_KDF_ITERATIONS = 600_000
        private const val RECOVERY_MIN_BYTES = 8 + 16 + 12 + 16
        private const val RECOVERY_MAX_BYTES = 16_384
        private val PKCS8_PREFIX = byteArrayOf(
            0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06,
            0x03, 0x2b, 0x65, 0x70, 0x04, 0x22, 0x04, 0x20
        )
        private val X509_PREFIX = byteArrayOf(
            0x30, 0x2a, 0x30, 0x05, 0x06, 0x03,
            0x2b, 0x65, 0x70, 0x03, 0x21, 0x00
        )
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
