# Private reviewer pilot

The default app listens only on this computer. The optional pilot mode uses a single OpenID Connect provider and a list of invited subjects. The local test suite simulates sign-in claims. No identity service, public URL or reviewer account was provisioned.

## Configure the host

1. Install the locked package with `uv sync --locked --python 3.12 --extra pilot --no-dev`. Use a persistent PostgreSQL database. In the web process and worker, set the same `DATABASE_URL`, `GIT_COMMIT` and `WORKER_MODE=external`. Set `WORKBENCH_ACCESS=oidc` on the web process before routing any traffic. Keep model and LangSmith credentials unset for an offline pilot.
2. Register the application with your identity provider. Register the HTTPS callback path `/oauth2callback` on your private hostname. Bind the app to loopback behind a TLS reverse proxy supporting WebSockets. Keep the database and worker private.
3. Mount a private `.streamlit/secrets.toml` based on [the example](../.streamlit/secrets.example.toml). Set the absolute callback URL, a strong random cookie secret, the client ID and secret, and the provider's HTTPS discovery URL. Use the exact issuer from discovery in `pilot.issuer`. Map each invited user's provider subject to a unique reviewer alias in `pilot.reviewers`. A subject is the `sub` claim for this application. Do not commit the filled file.
4. Run `python -m alembic upgrade head`, then `python -m invoice_eval.seed_demo` using the project environment. Start one `python -m invoice_eval.worker` and one `python main.py --server.port 8517`. Run both from the repository root and keep them supervised by the host.

Streamlit handles [login](https://docs.streamlit.io/develop/api-reference/user/st.login) and exposes the provider claims through [st.user](https://docs.streamlit.io/develop/api-reference/user/st.user). The app checks issuer, subject and expiry on each full rerun. All invited reviewers share the synthetic queue and comparison history. Their aliases come from the server. [Signing out](https://docs.streamlit.io/develop/api-reference/user/st.logout) applies to the current session. Close any other open tabs when ending a pilot.

## Acceptance check

- Verify an unlisted identity sees no queue. Check that an invited reviewer can save a verdict and cannot change the signed-in alias.
- Pause the worker and submit a comparison. Confirm it stays queued. Start the worker and refresh. The job should finish once and remain available after a web restart.
- Ask the reviewer to compare split deliveries, inspect a missed receipt, save a correction and download the decision record. Observe without coaching. Use the [pilot worksheet](decision.md) with permission.
- Keep every case in shadow mode. Agree on loss tolerance, sample size and the final policy before opening the reserved holdout. The app excludes that split from routine comparisons.

The pilot is ready for a real login test once the host, identity provider and invited subjects exist. The offline checks cannot verify provider redirects, TLS or access through your proxy.
