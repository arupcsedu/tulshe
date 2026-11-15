# Q20: actual pretrained release acceptance

The registry tests evaluate the existing licensed public synthetic SmolLM2-135M experiment in network-disabled pinned CPU containers. A forged after-loss must fail recomputation; changed signed manifest/adapter or missing/changed serving-code binding must fail validation. Exact tokenizer truncation/EOS overlap is tested with the actual tokenizer.

Public quote/admission/inference cases use a disposable PostgreSQL schema and a copied registry. They borrow already warm CPU release cells for unique, synthetic8-token jobs, preserving old quote pins through promotion and rollback. Shared routing is never changed. Pause and dataset withdrawal deny new admission without a hold. These checks establish local training/release mechanics, not human quality, tenant adapter import or production serving qualification.
