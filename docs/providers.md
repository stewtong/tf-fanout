<!-- register: setup guide | reader: developers with inference access | consumed: terminal -->
# Choose a worker endpoint

Your coding session can keep its current model. Only the workers use these settings. Start in the [repository checkout](../README.md#quickstart) with Python 3.11 or later. You can preview without a key.

| Example | Full HTTPS URL | Key variable | Requested model |
|---|---|---|---|
| [Token Factory](../examples/token-factory.toml) | [`https://api.tokenfactory.nebius.com/v1/chat/completions`](https://docs.tokenfactory.nebius.com/api-reference/inference/create-chat-completion) | `NEBIUS_API_KEY` | `deepseek-ai/DeepSeek-V4.1-Flash-1017` |
| [OpenRouter](../examples/openrouter.toml) | [`https://openrouter.ai/api/v1/chat/completions`](https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion) | `OPENROUTER_API_KEY` | `openai/gpt-oss-120b` |
| [Fireworks AI](../examples/fireworks.toml) | [`https://api.fireworks.ai/inference/v1/chat/completions`](https://docs.fireworks.ai/tools-sdks/openai-compatibility) | `FIREWORKS_API_KEY` | `accounts/fireworks/models/gpt-oss-120b` |

I ran live HTTPS jobs on Token Factory. The OpenRouter and Fireworks examples passed offline previews only. Confirm the model ID and access in your account before sending requests.

## Preview a route

Set the URL for the provider you want. These lines set addresses only. They make no requests.

```sh
export TF_CHAT_URL=https://api.tokenfactory.nebius.com/v1/chat/completions
export OPENROUTER_CHAT_URL=https://openrouter.ai/api/v1/chat/completions
export FIREWORKS_CHAT_URL=https://api.fireworks.ai/inference/v1/chat/completions
```

For example, preview two jobs on OpenRouter. Substitute `examples/fireworks.toml` or `examples/token-factory.toml` to try the other configurations.

```sh
python3 -m tf_fanout --config examples/openrouter.toml --dry-run -j 2 \
  --goal 'Does Retrieved contain the Expected value? Quote Retrieved and Answer.' \
  --job first examples/evals/run-a.txt --job second examples/evals/run-b.txt
```

Under `targets.openrouter`, look for `host` equal to `openrouter.ai`, `port` equal to 443 and `key_env` equal to `OPENROUTER_API_KEY`. The preview lists missing variables and omits key values. Verify the full URL separately. To run live, load the matching key through your secret manager and remove `--dry-run`. The probe and both jobs can incur charges. Each job sends its entire input to the provider.

## Use a different model or service

Copy one example to `tf-fanout.local.toml`. Set `model` to the exact ID your service accepts. Set `url_env` and `key_env` to the **names** of two environment variables you control. Supply the full URL and key in those variables. Preview with `--config tf-fanout.local.toml`.

The [HTTPS client](../tf_fanout/chat.py) uses bearer authentication and a non-streaming request to a path ending in `/chat/completions`. It requires a single assistant text reply with `finish_reason` set to `stop` and no tool calls. It rejects redirects and URLs with a query or fragment. The model must also follow the [probe and evidence rules](reference.md#choose-a-starting-model-or-pin-one).

## Approve every route before allowing fallback

The [cross-provider example](../examples/cross-provider-fallback.toml) tries Token Factory, then OpenRouter, then Fireworks. To preview that order, use the command above with `--config examples/cross-provider-fallback.toml`. Add `--prefer openrouter` to start with OpenRouter and allow Fireworks. Add `--route openrouter` instead to allow only the OpenRouter route. Every eligible route needs its settings before a live run.

Only a transient error during the availability check allows the CLI to try another route. The first model to pass gets the whole batch. After dispatch, a failed job stays on `HOLD`. See [troubleshooting](installation.md#troubleshooting) for status codes.

**A route pins the API destination you configured.** A gateway can still choose among upstream providers. [OpenRouter permits upstream fallback by default](https://openrouter.ai/docs/guides/routing/provider-selection). The CLI sends no provider selection options. Its records identify the requested model. If your organization restricts where files can go, check gateway policy or use a directly approved endpoint.
