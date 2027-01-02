# aiomvm

Async Python client of the API of the MVM Next Android app (unofficial, not affiliated with MVM). Used by [ha-mvm](https://github.com/FabianGabor/ha-mvm), the Home Assistant integration.

```python
request = AuthorizationRequest.create()
# The user opens request.url in a browser, logs in, and hands over the
# omniapp://login?code=... address that the browser was sent to.
auth = MvmAuth(session, on_refresh_token=store)
await auth.async_exchange(request, pasted)
client = MvmClient(session, auth)
meters = await client.async_get_meters()
invoices = await client.async_get_invoices()
# The meters and tariffs that an electricity invoice bills.
billing = await client.async_get_billing_data(invoices.invoices[0].number)
# The PDF also names the meter; reading it blocks, so do it in an executor.
pdf = await client.async_get_invoice_pdf(invoices.invoices[0].number)
billed = await loop.run_in_executor(None, parse_invoice_pdf, pdf, serials)
```

MVM protects the login form with reCAPTCHA, so there is no password login.

## Development

Pull requests go to the `dev` branch.

```sh
uv sync --locked
uv run --locked ruff check . && uv run --locked ruff format --check .
uv run --locked mypy --strict src
uv run --locked pytest --cov=aiomvm
```
