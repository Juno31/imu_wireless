Certificates of the simulated COHN camera (`sim_gopro.py`, `--sim-gopro-wifi`, `tests/test_gopro_cohn.py`).

They were made with `openssl` on 2026-12-11 for the simulator only and protect nothing: `ca.crt` is the simulated
camera's root certificate (what a real camera hands out during the WiFi setup), `cam.crt` / `cam.key` are the
server certificate for 127.0.0.1 signed by it, and `other_ca.crt` is an unrelated root for the test that a wrong
certificate is refused. The root's private key was deleted. Valid for 20 years.
