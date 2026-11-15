# Private provider gateway

The importable Python implementation lives in `services/provider_gateway/` because Python module names cannot contain `-`. `ProviderGateway` persists intent before simulated remote acceptance, correlates a stable vendor request key, and never repeats an uncertain submit. It provides submit/status/poll/cancel, signed callback dedupe, immutable request hashes, spend/unit caps, scoped consent/assets, provider suspension and terminal arbitration. The SQLite store contains only local simulator operations; wallet and customer job truth remain in the control plane's PostgreSQL transaction.

```sh
python3 -m unittest services.provider_gateway.test_gateway -v
```

Only `fixture-provider` is registered. The external video/audio fixture routes are genuine durable adapter mechanics and synthetic deliverables. Calling any live provider identifier fails before dispatch. No credential, supplier rate, licensed resale permission, production callback contract or real provider evidence is supplied. Enablement needs an independently implemented and qualified documented vendor adapter, explicit approved terms/region/rate, scoped secret injection and the live sandbox gate; this module does not claim a real supplier integration.
