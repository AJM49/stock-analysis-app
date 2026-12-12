# V1.5.1 Portfolio price coverage

On Portfolio → Overview, the owner sees which positions lack a usable dated close and, when available, the last cached date. A close older than five calendar days is historical. It remains in the cache but does not contribute to current value, gains, allocation, current risk calculations, or a new portfolio snapshot.

**Refresh missing prices** is manual. It sends daily-price requests for up to five affected symbols, tries previously unattempted symbols before prior failures, and stops the batch at the first provider limit or missing configuration. It does not request company overviews. Review the per-ticker outcomes under the coverage panel. A message that the provider returned no quote does not establish that the symbol is invalid.

A successful refresh appends validated dated prices. Existing good dates and older history are retained; if the write fails, the app does not mark that ticker updated. Existing saved positions and snapshots are unchanged. A normal Research or Portfolio page load does not spend provider quota.
