# LeadKit source register

This register is a product policy, not legal advice. Check the linked terms and the selected dataset/provider terms again before enabling a source. LeadKit never scrapes map portals, directories, social networks, or pages outside their documented APIs/feeds. Each plugin has a repository manifest at `sources/<id>/source.toml`; the same manifests are packaged under `src/leadkit/sources/` and validated by the runtime before a source can run.

| Source | Direction | Terms / documentation | Rate policy in LeadKit | Auth | Default | Status |
|---|---|---|---|---|---|---|
| OpenStreetMap Overpass + Nominatim | Supply | [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/), [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) | Nominatim ≤1 request/sec; sequential Overpass with backoff and mirror fallback | No | On | Allowed with attribution, caching and public-instance limits; ODbL data |
| Wikidata SPARQL | Supply | [Wikidata licensing](https://www.wikidata.org/wiki/Wikidata:Licensing), [data access](https://www.wikidata.org/wiki/Wikidata:Data_access) | 0.2 request/sec; bounded radius and result limit | No | On | CC0 structured data; query politely |
| Hacker News / Algolia | Demand | [HN Algolia API](https://hn.algolia.com/api), [Algolia terms](https://www.algolia.com/policies/terms) | 1 request/sec; Algolia documents 10,000 requests/hour/IP | No | On | Public search API; preserve original HN item links |
| Remote OK | Demand | [Remote OK FAQ and feeds](https://remoteok.com/faq) | 0.5 request/sec | No | On | Public JSON/RSS feeds; credit Remote OK and link to original posts |
| We Work Remotely | Demand | [Public RSS feed terms](https://weworkremotely.com/remote-job-rss-feed) | 0.5 request/sec | No | On | Feed expressly available for use with attribution and original links |
| GitHub help-wanted issues | Demand | [REST Search API](https://docs.github.com/en/rest/search/search), [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) | 0.15 request/sec; GitHub search unauthenticated limit 10/min | Optional token | On | Public REST API only; issues only (not Discussions); honor rate limits |
| data.gov.in | Supply | [Government Open Data License](https://data.gov.in/Godl) | 0.2 request/sec plus dataset-specific quota | API key | Off | Only use a dataset whose own license/metadata permits this use; attribution required |
| User CSV | Supply / demand | User must confirm rights; [contributing guide](../CONTRIBUTING.md) | Local file only | No | Opt-in | User is responsible for provenance and lawful use |
| Reddit | Demand | [Reddit Data API Terms](https://redditinc.com/policies/data-api-terms), [Responsible Builder Policy](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy) | No requests | OAuth/app approval | Off | **Disabled.** Reddit requires approval before API access and explicit written approval for commercial use. LeadKit does not use public JSON/RSS as a workaround. |
| Geoapify Places | Supply | [Geoapify terms](https://www.geoapify.com/terms-and-conditions/), [API information](https://www.geoapify.com/) | 0.2 request/sec; plan quotas still apply | API key | Off | Conditional. Free-tier commercial use has limitations; verify current plan, storage rights and required OSM/Geoapify attribution before enabling. |
| Google Places | Supply | [Places API policies](https://developers.google.com/maps/documentation/places/web-service/policies), [Google Maps terms](https://cloud.google.com/maps-platform/terms) | Not called by auto | API key | Off | **Not enabled for lead persistence.** Google restricts exporting, indexing and storing Places business content outside its services. Place IDs have a limited exception; that does not make a persistent sales-lead database compliant. |
| Foursquare Places | Supply | [API license agreement](https://foursquare.com/legal/terms/apilicenseagreement/), [usage guidelines](https://docs.foursquare.com/developer/reference/usage-guidelines-personalization-apis) | Not called by auto | API key | Off | Disabled pending confirmation that retention, display attribution and anti-crawling terms permit this lead workflow. |
| HERE | Supply | [HERE Platform Terms](https://legal.here.com/us-en/terms/here-platform-terms) | No requests | API key | Off | **Prohibited for this use.** The terms prohibit extracting sales-lead information, category-specific business listings and marketing lists. |

## Data handling

- Source requests use a descriptive `LeadKit/<version>` User-Agent, bounded response sizes, timeouts, per-host pacing and retry/backoff.
- The default SQLite database is `~/.leadkit/leads.sqlite3`. It is not uploaded, synchronized, or committed to the repository.
- `leadkit export --dashboard` is an explicit user-triggered export. The user chooses its destination and is responsible for keeping that file private.
- Suppression entries are applied before records are persisted or exported.
- Public content is not permission to contact someone. Verify context, follow the applicable law and platform rules, and honor opt-outs.
- The Reddit, Google Places, Foursquare and HERE entries are deliberately non-executable in the automatic engine. Terms change; re-check before changing their status.

## Known source limits

Wikidata coverage is uneven and many local SMBs have no Wikidata item. Public job feeds contain employment posts, not necessarily agency/freelance buyers. The HN "Who wants to be hired" thread contains service-provider offers; those are classified as `provider_offer` and score-capped so they are not mistaken for buyer leads. GitHub's REST search endpoint returns issues, not Discussions.
