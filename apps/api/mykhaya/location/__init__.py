"""Location Services (docs/architecture/location-services.md).

A shared internal capability, initially used by Calendar:

* ``snapshot``  - the stored selected-place snapshot, the effective-location
  projection for recurring occurrences, and the one set of rules every
  Calendar write path uses to resolve a location change.
* ``config``    - the PCC ``location_services`` setting and deployment ceilings.
* ``photon``    - the private Photon adapter (fixed path, bounded, never logs
  the query).
* ``service``   - search orchestration: permissions are checked by the router;
  this module applies rate limits, the circuit breaker, short-lived selection
  references and aggregate usage counters.
"""
