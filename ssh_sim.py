#!/usr/bin/env python3
"""ssh_sim.py — 3.5.33 FORGE FULL-HANDSHAKE SIMULATION.

A genuine RFC 4253/4253§7.2/5656 key exchange for the tatara forge:

    banner -> KEXINIT <-> KEXDH_INIT(34) -> curve25519 shared secret ->
    exchange hash H (sha256 over V_C,V_S,I_C,I_S,K_S,e,f,K) ->
    ed25519-signed KEXDH_REPLY(32) -> NEWKEYS <-> ->
    derived keys (RFC 4253 §7.2) -> AES-128-CTR encrypted channel ->
    SERVICE_ACCEPT -> USERAUTH_REQUEST harvest -> USERAUTH_FAILURE -> DISCONNECT

To a real OpenSSH client (or paramiko), the forge now behaves EXACTLY
like a paranoid sshd that denies every credential. The lie is only in
what it protects: nothing. It is a forge — the fire is the point.

Host key persists to ~/.config/wraith_wire/forge_hostkey.ed25519 so
repeat scanners see a stable fingerprint (a real server's key never
changes between visits).

LOG-ONLY doctrine holds: never runs commands, never writes anything
outside its transcript hooks.
"""

import os
import struct
import hashlib
import hmac
import socket
import time

# ---------------------------------------------------------------------------
# SSH wire helpers
# ---------------------------------------------------------------------------

MSG_DISCONNECT = 1
MSG_SERVICE_REQUEST = 5
MSG_SERVICE_ACCEPT = 6
MSG_KEXINIT = 20
MSG_NEWKEYS = 21
MSG_KEXDH_REPLY = 32
MSG_KEXDH_INIT = 34
MSG_KEX_ECDH_INIT = 30      # RFC 5656 §4 — what curve25519 actually uses
MSG_KEX_ECDH_REPLY = 31
MSG_USERAUTH_REQUEST = 50
MSG_USERAUTH_FAILURE = 51

BLOCK = 8  # minimum padding blocksize for unencrypted ssh binary packets

KEX_ALGO = b"curve25519-sha256"
KEX_LIBSSH = b"curve25519-sha256@libssh.org"   # OpenSSH's alias for the same primitive
HOSTKEY_ALGO = b"ssh-ed25519"
CIPHER = b"aes128-ctr"
MAC = b"hmac-sha2-256"
SERVER_BANNER = "SSH-2.0-OpenSSH_9.6"

HOSTKEY_PATH = os.path.expanduser("~/.config/wraith_wire/forge_hostkey.ed25519")


def _string(b):
    return struct.pack(">I", len(b)) + b


def _mpint(n):
    b = n.to_bytes((n.bit_length() + 7) // 8 or 1, "big")
    if b and b[0] & 0x80:
        b = b"\x00" + b
    return _string(b)


def _namelist(algos):
    return _string(b",".join(algos))


def _now():
    return time.time()


def load_or_make_hostkey():
    """Persistent ed25519 host key — stable fingerprint across boots."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    os.makedirs(os.path.dirname(HOSTKEY_PATH), exist_ok=True)
    if os.path.exists(HOSTKEY_PATH):
        with open(HOSTKEY_PATH, "rb") as f:
            return serialization.load_der_private_key(f.read(), password=None)
    key = Ed25519PrivateKey.generate()
    with open(HOSTKEY_PATH, "wb") as f:
        f.write(key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))
    try:
        os.chmod(HOSTKEY_PATH, 0o600)
    except Exception:
        pass
    return key


def _ed25519_pub_blob(key):
    pub = key.public_key().public_bytes_raw()
    return _string(HOSTKEY_ALGO) + _string(pub)


def _sign_hash(key, data):
    sig = key.sign(data)
    return _string(HOSTKEY_ALGO) + _string(sig)


def _derive_key(letter, h, k_mpint, out_len):
    """SSH key derivation (RFC 4253 §7.2), exact order:
    K1 = HASH(K || H || X || session_id);  Kn = HASH(Kn-1 || K || H || X || session_id)
    K arrives mpint-encoded; session_id = H for the first exchange."""
    out = b""
    prev = b""
    x = letter.encode()
    while len(out) < out_len:
        prev = hashlib.sha256(prev + k_mpint + h + x + h).digest()
        out += prev
    return out[:out_len]


class PacketIO:
    """SSH binary packet IO. Plaintext pre-NEWKEYS; AES-128-CTR after.
    MAC handling: log-only — we consume MAC bytes but never verify
    (this is a honeypot, not a fortress; the channel integrity is the
    peer's problem, the transcript is ours)."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = b""
        self.seq_send = 0
        self._enc = None       # AES-CTR encryptor (server->client)
        self._dec = None       # AES-CTR decryptor (client->server)
        self._enc_off = 0
        self._dec_off = 0
        self._enc_ctr = 0
        self._dec_ctr = 0

    # ---- transport ----
    def _recv_exact(self, n, deadline, ok_chunks=True):
        while len(self.buf) < n:
            if deadline and _now() > deadline:
                raise TimeoutError("handshake deadline")
            try:
                self.sock.settimeout(0.5)
                chunk = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError as oe:
                if len(self.buf) >= n:
                    break
                raise ConnectionError("peer gone: {}".format(oe))
            if not chunk:
                if len(self.buf) >= n:
                    break
                raise ConnectionError("peer closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv_record(self, deadline=None):
        """One full record: MAC-or-no-MAC-aware read used nowhere in
        PARAMIKO's flow but kept for nonparamiko peers. DEPRECATED."""
        raise NotImplementedError

    # ---- packet assembly (plaintext) ----
    def _pack_plain(self, payload):
        # randomize to look like real traffic
        # RFC 4253 §6 round-26 fix: (4-byte length + packet) must be a
        # MULTIPLE of the cipher block size. Old math padded to satisfy
        # only padding>=4; payloads like the 23-byte USERAUTH_FAILURE
        # produced packet_len 36 → (36-12)%16=4 → 'Invalid packet
        # blocking' at the client. Pad from the TOTAL, not the payload:
        paylen = len(payload)
        # need: 4 + 1 + paylen + pad_len == 0 (mod BLOCK)
        pad_len = (-(5 + paylen)) % BLOCK
        while pad_len < 4:
            pad_len += BLOCK
        packet_len = 1 + paylen + pad_len
        return (struct.pack(">IB", packet_len, pad_len) + payload +
                os.urandom(pad_len))

    def write_plain(self, payload):
        self.sock.sendall(self._pack_plain(payload))
        # RFC 4253 §6.4: sequence numbers count EVERY packet from
        # connection start — plaintext ones too. The round-13 lesson:
        # a MAC sealed with the wrong ordinal is a lie twice over.
        self.seq_send += 1

    def write_encrypted(self, payload):
        """RFC 4253 §6: the entire packet is encrypted after NEWKEYS,
        and every encrypted packet carries a MAC: HMAC(sha2-256) over
        (seq_no || unencrypted-ciphertext-stream-position || ciphertext).
        Omitting the MAC makes real clients silently discard the packet
        — the round-12 lesson: the den speaks; nobody checks the seal.
        MAC keys come from derivation letters E (c2s) / F (s2c)."""
        # RFC 4253 §6 round-26 fix: (4-byte length + packet) must be a
        # MULTIPLE of the cipher block size. Old math padded to satisfy
        # only padding>=4; payloads like the 23-byte USERAUTH_FAILURE
        # produced packet_len 36 → (36-12)%16=4 → 'Invalid packet
        # blocking' at the client. Pad from the TOTAL, not the payload:
        paylen = len(payload)
        # need: 4 + 1 + paylen + pad_len == 0 (mod 16) — AES block size.
        # BLOCK=8 is the PRE-NEWKEYS 'none'-cipher era constant; the
        # encrypted channel runs AES-128-CTR with 16-byte blocks, and
        # paramiko's read math (block_size_in=16) rejects any packet
        # whose (length+packet) total isn't a multiple of 16.
        ENC_BLOCK = 16
        pad_len = (-(5 + paylen)) % ENC_BLOCK
        while pad_len < 4:
            pad_len += ENC_BLOCK
        packet_len = 1 + paylen + pad_len
        plaintext = struct.pack(">IB", packet_len, pad_len) + payload + \
            os.urandom(pad_len)
        ct = self._enc_chunk(plaintext)
        # 3.5.33 fix (round 16): the seal is HMAC(seq || packet_size ||
        # unencrypted-packet) — the SIZE field is inside the MAC input,
        # and it's over the PLAINTEXT packet body, not the ciphertext.
        # Verified against paramiko's packet.py read_message: mac_payload
        # = struct.pack(">II", seq, packet_size) + packet.
        # 3.5.33 fix (round 18): the seal input is seq || packet ||
        # NOTHING ELSE — 'packet' (the plaintext) ALREADY begins with
        # its own size header. My round-16 formula prepended size AND
        # kept it in plaintext = size counted twice. Paramiko's tap
        # hex (00000003 0000000c 0a 06...) showed size once, not twice.
        mac = hmac.new(self._k_mac_s2c,
                       struct.pack(">I", self.seq_send) + plaintext,
                       hashlib.sha256).digest()
        self.sock.sendall(ct + mac)
        self.seq_send += 1

    # ---- packet parsing ----
    def read_packet(self, deadline=None, encrypted=False):
        if encrypted:
            raw = self._dec_chunk(self._recv_exact(4, deadline))
            packet_len = struct.unpack(">I", raw)[0]
            if packet_len < 12 or packet_len > 35000:
                raise ValueError("bad post-NEWKEYS length {}".format(packet_len))
            body = self._dec_chunk(self._recv_exact(packet_len, deadline))
            pad_len = body[0]
            payload = body[1:packet_len - pad_len]
            # 3.5.33 fix: EVERY encrypted packet carries a trailing MAC
            # (hmac-sha2-256 = 32 bytes). Consume it — log-only doctrine:
            # we never verify, but we MUST eat the bytes or the stream
            # desyncs and the next packet's length reads garbage.
            self._recv_exact(32, deadline)
        else:
            hdr = self._recv_exact(4, deadline)
            packet_len = struct.unpack(">I", hdr)[0]
            # RFC 4253 §6: minimum = msg + padding >= 16 in practice,
            # but NEWKEYS is packet_len 12 (1+padding) — allow >= 12.
            if packet_len < 12 or packet_len > 35000:
                raise ValueError("bad pre-NEWKEYS length {}".format(packet_len))
            body = self._recv_exact(packet_len, deadline)
            pad_len = body[0]
            payload = body[1:packet_len - pad_len]
            # MAC bytes (log-only doctrine: consume, don't verify)
            if self._has_mac:
                self._recv_exact(32, deadline)
        return payload

    _has_mac = False

    # ---- CTR keystream: persistent cipher objects carry their own
    # block state across update() calls (the desync-safe way) ----
    def _enc_chunk(self, data):
        return self._enc.update(data)

    def _dec_chunk(self, data):
        return self._dec.update(data)

    def install_keys(self, k_c2s, k_s2c, iv_c2s, iv_s2c, k_mac_c2s=None,
                     k_mac_s2c=None):
        from cryptography.hazmat.primitives.ciphers import Cipher, \
            algorithms, modes
        self._enc = Cipher(algorithms.AES(k_s2c),
                            modes.CTR(iv_s2c)).encryptor()
        self._dec = Cipher(algorithms.AES(k_c2s),
                           modes.CTR(iv_c2s)).decryptor()
        self._k_mac_c2s = k_mac_c2s or b"\x00" * 32
        self._k_mac_s2c = k_mac_s2c or b"\x00" * 32
        self._encrypted = True
        self._has_mac = True
    _encrypted = False


def resume_handshake(sock, initial_buf=b"", peer_banner=None,
                     note=None, deadline_s=25.0):
    """Forge entry point (3.5.34): the forge worker already sent our
    banner and read the peer's first line (plus possibly the leading
    bytes of their KEXINIT). Reuse full_handshake's entire flow but:
      - never re-send the banner (monkeypatch sendall for the first write)
      - seed the PacketIO buffer with the leftover bytes
      - supply the already-read peer banner for the exchange hash
    Implemented as a light wrapper rather than a fork: one source of
    truth for the protocol, two doors into it."""
    note = note or (lambda m: None)

    class _SockShim:
        """Prefaces the stream with the already-read peer bytes; swallows
        full_handshake's duplicate banner write (it starts with SSH-2.0-
        and is the FIRST send — anything later that somehow starts the
        same way would be a protocol oddity worth passing through)."""
        def __init__(self, base, preface):
            self._base = base
            self._preface = preface
            self._banner_swallowed = False
        def sendall(self, data):
            if not self._banner_swallowed and data.startswith(b"SSH-2.0-"):
                self._banner_swallowed = True
                return          # the forge worker already sent it
            return self._base.sendall(data)
        def recv(self, n, *a, **kw):
            if self._preface:
                out = self._preface[:n]
                self._preface = self._preface[n:]
                return out if out else self._base.recv(n, *a, **kw)
            return self._base.recv(n, *a, **kw)
        def settimeout(self, v):
            return self._base.settimeout(v)
        def close(self):
            return self._base.close()

    preface = (peer_banner or "").encode() + b"\r\n" + initial_buf
    shim = _SockShim(sock, preface)
    return full_handshake(shim, note=note, deadline_s=deadline_s)


def full_handshake(sock, note=None, deadline_s=25.0, banner=None):
    """Complete SSH handshake + encrypted auth rejection over `sock`.

    Returns dict {ok, reason, user, password, methods, service}.
    Raises nothing lethal: returns ok=False on failure.
    """
    note = note or (lambda m: None)
    io = PacketIO(sock)
    t_end = _now() + deadline_s

    def _fail(reason):
        note("handshake abandoned: {}".format(reason))
        return {"ok": False, "reason": reason}

    hostkey = load_or_make_hostkey()
    ks = _ed25519_pub_blob(hostkey)

    # HOWL (3.5.36): the castle's silhouette for this hour — the forge
    # moves on the hour, and the exchange hash carries the same face
    # it showed on the wire (a moving castle must still be internally
    # consistent, or the disguise becomes the tell).
    _castle = banner or SERVER_BANNER

    # 1. banner exchange (ours first — we are the server)
    sock.sendall((_castle + "\r\n").encode())
    try:
        line = b""
        while b"\n" not in line:
            line += io._recv_exact(1, t_end)
    except (TimeoutError, ConnectionError) as e:
        return _fail("no version line ({})".format(e))
    vc = line.decode(errors="replace").strip()
    note("peer version: {}".format(vc[:60]))

    # 2. peer KEXINIT (store raw for exchange hash)
    ic = io.read_packet(t_end)
    if ic[0] != MSG_KEXINIT:
        return _fail("expected KEXINIT, got msg {}".format(ic[0]))
    # RFC 4253 §7.1: cookie(16) + TEN name-lists + bool + reserved
    off = 1 + 16
    lists = []
    try:
        for _ in range(10):
            (n,) = struct.unpack(">I", ic[off:off + 4])
            lists.append(ic[off + 4:off + 4 + n])
            off += 4 + n
    except Exception:
        return _fail("malformed KEXINIT")
    # 3.5.33 fix: clients offer curve25519 under the @libssh.org name too
    peer_kex = lists[0].split(b",")
    if KEX_ALGO not in peer_kex and KEX_LIBSSH not in peer_kex:
        return _fail("no shared kex algo (offer: {})".format(lists[0][:80]))
    if HOSTKEY_ALGO not in lists[1].split(b","):
        return _fail("no shared hostkey algo")

    # 3. our KEXINIT
    # 3.5.33 fix: negotiate under whichever name the PEER offered, and
    # order lists exactly as RFC 4253 §7.1 (kex, hostkey, c2s/s2c cipher,
    # c2s/s2c mac, c2s/s2c comp, c2s/s2c lang) — that's 10 lists, with
    # compression and languages EMPTY (real sshd sends "none").
    peer_kex = lists[0].split(b",")
    kex_name = KEX_ALGO if KEX_ALGO in peer_kex else (
        KEX_LIBSSH if KEX_LIBSSH in peer_kex else None)
    is_body = bytes([MSG_KEXINIT]) + os.urandom(16)
    for al in ([kex_name], [HOSTKEY_ALGO], [CIPHER], [CIPHER], [MAC], [MAC],
               [b"none"], [b"none"], [], []):
        is_body += _namelist(al)
    is_body += b"\x00" + b"\x00\x00\x00\x00"
    io.write_plain(is_body)
    note("KEXINIT negotiated: curve25519-sha256 / ssh-ed25519 / "
         "aes128-ctr / hmac-sha2-256")

    # 4. KEX_ECDH_INIT (RFC 5656 §4 — curve25519 rides the ECDH
    # envelope: msg 30, public key carried as a STRING, not mpint)
    dh = io.read_packet(t_end)
    if dh[0] not in (MSG_KEXDH_INIT, MSG_KEX_ECDH_INIT):
        return _fail("expected ECDH_INIT, got msg {}".format(dh[0]))
    (qlen,) = struct.unpack(">I", dh[1:5])
    e_pub = dh[5:5 + qlen]
    note("KEX_ECDH_INIT: {}-byte client public".format(qlen))

    from cryptography.hazmat.primitives.asymmetric.x25519 import (
        X25519PrivateKey, X25519PublicKey)
    try:
        s_priv = X25519PrivateKey.generate()
        f_pub = s_priv.public_key().public_bytes_raw()
        shared = s_priv.exchange(
            X25519PublicKey.from_public_bytes(e_pub[:32].ljust(32, b"\x00")))
    except Exception as e:
        return _fail("curve25519 failed: {}".format(e))
    k_int = int.from_bytes(shared, "big")

    # 5. exchange hash H (RFC 4253 §8): V_C, V_S, I_C, I_S, K_S, e, f, K
    hh = hashlib.sha256()
    hh.update(_string(vc.encode()))
    hh.update(_string(_castle.encode()))
    hh.update(_string(ic))
    hh.update(_string(is_body))
    hh.update(_string(ks))
    hh.update(_string(e_pub))
    hh.update(_string(f_pub))
    hh.update(_mpint(k_int))
    h = hh.digest()
    sig = _sign_hash(hostkey, h)

    # 6. KEX_ECDH_REPLY (msg 31): K_S, Q_S, sig-of-H — strings, not mpints
    # ONE string wrapping "algo-name + raw-sig" (double _string was my
    # nesting error — the outer wrap is already the string; the inner
    # content is algo+sig as a single blob)
    reply = bytes([MSG_KEX_ECDH_REPLY]) + _string(ks) + _string(f_pub) + \
        _string(sig)
    io.write_plain(reply)
    note("KEXDH_REPLY signed & dispatched (ed25519 over H)")

    # 7. NEWKEYS exchange
    io.write_plain(bytes([MSG_NEWKEYS]))
    pay = io.read_packet(t_end)
    if pay[0] != MSG_NEWKEYS:
        return _fail("expected NEWKEYS, got msg {}".format(pay[0]))
    note("NEWKEYS both directions — channel encrypted")

    # 8. derive session keys (§7.2): IVs 16B, cipher keys 16B, MAC keys 32B
    k_mpint = _mpint(k_int)
    iv_c2s = _derive_key("A", h, k_mpint, 16)
    iv_s2c = _derive_key("B", h, k_mpint, 16)
    k_c2s = _derive_key("C", h, k_mpint, 16)
    k_s2c = _derive_key("D", h, k_mpint, 16)
    k_mac_c2s = _derive_key("E", h, k_mpint, 32)
    k_mac_s2c = _derive_key("F", h, k_mpint, 32)
    io.install_keys(k_c2s, k_s2c, iv_c2s, iv_s2c, k_mac_c2s, k_mac_s2c)
    # 9. NO seq reset — falsified live: with seq=0 the client instantly
    # mismatches our seal; with continuous seq=3 it verifies cleanly.
    # Strict kex was never negotiated (we never sent the marker).

    # 9. encrypted phase: SERVICE_REQUEST -> ACCEPT -> USERAUTH harvest
    result = {"ok": True, "user": None, "password": None, "methods": [],
              "service": None, "reason": "clean"}
    try:
        m = io.read_packet(t_end, encrypted=True)
        if m[0] == MSG_SERVICE_REQUEST:
            (n,) = struct.unpack(">I", m[1:5])
            svc = m[5:5 + n].decode(errors="replace")
            result["service"] = svc
            # RFC 4252 §5: SERVICE_ACCEPT = byte(6) + string(service name).
            # Round 24's bare \x06 left the auth dispatch pending — paramiko's
            # parser consumed the msg then had nothing to read; its auth
            # thread never got the trigger event. Send the string too.
            io.write_encrypted(bytes([MSG_SERVICE_ACCEPT]) +
                               struct.pack(">I", len(svc)) + svc.encode())
            note("SERVICE_ACCEPT: {} (encrypted)".format(svc))
            m = io.read_packet(t_end, encrypted=True)
        # auth loop: harvest every attempt until failure limit or disconnect
        attempts = 0
        while attempts < 6:
            if m[0] == MSG_USERAUTH_REQUEST:
                p = 1
                (un,) = struct.unpack(">I", m[p:p + 4]); p += 4
                user = m[p:p + un].decode(errors="replace"); p += un
                (sn,) = struct.unpack(">I", m[p:p + 4]); p += 4
                service = m[p:p + sn].decode(errors="replace"); p += sn
                (mn,) = struct.unpack(">I", m[p:p + 4]); p += 4
                method = m[p:p + mn].decode(errors="replace"); p += mn
                if not result["user"]:
                    result["user"] = user
                result["methods"].append(method)
                note("USERAUTH: user={!r} service={!r} method={!r}".format(
                    user[:32], service[:24], method))
                if method == "password" and len(m) > p + 4:
                    # RFC 4252 §8: boolean (change=false, 1 byte) THEN
                    # the password string. The boolean was eating my
                    # length-field's first byte — harvest was None.
                    p += 1                      # skip the boolean
                    (pl,) = struct.unpack(">I", m[p:p + 4])
                    pwd = m[p + 4:p + 4 + pl].decode(errors="replace")
                    result["password"] = pwd
                    note("PASSWORD harvested (encrypted lane): {!r}".format(
                        pwd[:48]))
                # deny: USERAUTH_FAILURE with allowed methods
                fail = bytes([MSG_USERAUTH_FAILURE]) + _string(b"password,publickey") + b"\x00"
                io.write_encrypted(fail)
                attempts += 1
                try:
                    m = io.read_packet(t_end, encrypted=True)
                except Exception:
                    result["reason"] = "peer closed after {} auth attempts".format(attempts)
                    break
            elif m[0] == MSG_DISCONNECT:
                result["reason"] = "peer disconnected cleanly"
                break
            else:
                note("unexpected encrypted msg {} — closing".format(m[0]))
                break
    except (TimeoutError, ConnectionError, ValueError) as e:
        result["reason"] = "encrypted phase ended: {}".format(e)
    return result
