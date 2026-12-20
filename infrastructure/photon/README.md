# Photon tools (Location Services)

Owner-run tools for the self-hosted Photon server. MyKhaya has no SSH,
filesystem or remote-execution access to the Photon host, and these tools do
not change that. Nothing here holds a private address, path or credential;
supply them on the command line or in local configuration that is never
committed. See `docs/architecture/location-services.md` §21.

## Search quality comparison (Release B.1, Batch 0)

`photon_quality_check.py` (Python 3.10+, standard library only) sends a fixed
set of **public** fixture searches (`quality-fixtures.json`) to Photon. Each
fixture is sent in five variants:

- 5 results;
- 15 results;
- 15 results filtered to the fixture's country;
- 15 results with `lang=en`;
- 15 results with both the country filter and `lang=en`.

It also reads `/status` once. The requests run one at a time, with a delay
between them, a timeout, and no retries or redirects. The output keeps only
public geographic fields.

1. On a machine that can reach Photon (for example the Photon host itself):

   ```sh
   python3 photon_quality_check.py --base-url http://127.0.0.1:2322 --output photon-quality.json
   ```

2. Share `photon-quality.json`. It contains only the fixtures, Photon's
   public results and its `/status` reply.
3. The report runs in the MyKhaya API environment, against MyKhaya's own
   result parser, and sends no request:

   ```sh
   python -m mykhaya.tools.photon_quality_report --input photon-quality.json --json report.json
   ```

   For each fixture it gives the rank after MyKhaya's parsing in each
   variant, and the most likely cause of a miss. The possible causes are:
   - `result_limit`;
   - `geographic_context`;
   - `language`;
   - `mykhaya_parsing`;
   - `not_returned` (coverage, freshness, or ranking beyond 15).

Never add a private address, a customer search or anything derived from
customer data to the fixtures.
