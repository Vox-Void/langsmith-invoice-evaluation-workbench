# Run a private pilot with a reviewer

By default, only someone on your computer can open the app. To invite a reviewer, you'll need a private host, a PostgreSQL database and an OpenID Connect provider. The local tests simulate sign-in. You'll still need to set up the reviewer accounts and check that sign-in works through your own proxy.

## Set up the app and worker

1. Run `uv sync --locked --python 3.12 --extra pilot --no-dev` from the project folder.
2. Give the app and worker the same `DATABASE_URL`, `GIT_COMMIT` and `WORKER_MODE=external`. Use a persistent PostgreSQL database so reviews survive a restart. Leave the model and LangSmith keys unset if you want to run the comparisons locally.
3. Set `WORKBENCH_ACCESS=oidc` on the app **before you let anyone connect**. Keep the app bound to the loopback address behind a TLS reverse proxy that supports WebSockets. Keep the database and worker private.
4. Register the app with your identity provider. Use your private HTTPS URL with `/oauth2callback` at the end as the callback URL.

## Invite reviewers

Make a private copy of [the example settings](../.streamlit/secrets.example.toml) at `.streamlit/secrets.toml` on the server. Keep this file out of Git.

- Under `auth`, enter the full callback URL, a strong random cookie secret, the client ID and secret, and the provider's HTTPS discovery URL.
- For `pilot.issuer`, copy the exact issuer value from the provider's discovery document.
- Under `pilot.reviewers`, give each reviewer a unique alias. Use their `sub` claim as the key. This is the ID your provider assigns to that person for this app.

Streamlit handles [sign-in](https://docs.streamlit.io/develop/api-reference/user/st.login). Each time the full app reruns, it checks the issuer, reviewer ID and expiry time from [st.user](https://docs.streamlit.io/develop/api-reference/user/st.user). Reviewers share the same synthetic queue and comparison history.

## Start the pilot

Run `python -m alembic upgrade head`, then `python -m invoice_eval.seed_demo` in the project environment. Start one worker with `python -m invoice_eval.worker` and one web process with `python main.py --server.port 8517`. Run both from the project folder and use your host's process manager to keep them running.

## What to check

- Test the HTTPS redirect and sign-in through your proxy. An uninvited account should see no invoices. An invited reviewer should be able to save a decision under the alias you assigned, with no option to change it.
- Pause the worker and run a comparison. It should stay queued. Restart the worker and refresh the page. Check that the job finishes once and that the results are still there after you restart the app.
- Ask the reviewer to compare split deliveries, find the missed receipt, save a correction and download the decision record. Let them work through it on their own. Ask permission before recording observations in the [pilot worksheet](decision.md).
- Keep a human in charge of every decision during the pilot. Agree on the policy, sample size and acceptable loss before looking at the holdout cases. The app leaves those cases out of routine comparisons.
- [Signing out](https://docs.streamlit.io/develop/api-reference/user/st.logout) applies to the current session. Close any other open tabs when you finish.
