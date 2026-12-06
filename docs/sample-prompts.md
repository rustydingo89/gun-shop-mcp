# Sample prompts

Realistic things a small shop asks at the counter or in the back office, grouped by server.
The ones marked **(demo)** work word for word in demo mode (`GUNSHOP_DEMO=1`), because they use
the invented records that ship with the repo. The rest show the same tools on real data.

## atf-ffl: who can take a transfer?

- **(demo)** "Which FFLs within 15 miles of ZIP 00101 can take a transfer? Nearest first."
- **(demo)** "List every licensee in ZIP 00108, including collectors."
- **(demo)** "Is license 9-99-900-01-1A-90001 on the current list? What type is it?"
- **(demo)** "Look up the FFL ending in 90005."
- **(demo)** "Which list is loaded, and how old is it?"
- "A buyer in 30301 wants a rifle shipped. Give me three dealers within 20 miles who can receive it."
- "Do we have anyone named 'Pawn' within 50 miles of 75001?"
- "I saved 1126-ffl-list.csv in the import folder. Refresh the FFL list from it."

Notes: distances are ZIP-centroid estimates, and the ATF list does not show SOT status.
Addresses and phones are hidden unless the operator sets `ATF_FFL_SHOW_ADDRESSES=1`.

## fastbound: what is in the bound book?

- **(demo)** "Is serial FAKE0001 still in the book? When did it come in?"
- **(demo)** "Show everything we acquired from Example Wholesale since October 1."
- **(demo)** "What did we dispose of after November 1? Include the items on each disposition."
- **(demo)** "Find the item with POS number POS-1003."
- **(demo)** "Which silencers are in the book that have not been disposed of?"
- "Pull up the acquisition on PO 4471 and list its items."
- "Find the contact record for the FFL 1-57-XXX-XX-XX-12345."
- With writes enabled: "Create a pending acquisition from Example Wholesale for two Demo 1
  pistols, serials FAKE0101 and FAKE0102, dated today. Show me the preview first."

Notes: reads only unless the operator sets `FASTBOUND_ALLOW_WRITES=1`. Every write returns a
preview first and sends only with `confirm=true`. Commits are permanent bound-book entries.

## gunbroker: what is it worth?

- **(demo)** "What are Example Arms Demo 1 pistols going for on GunBroker? Buy-now and auction."
- **(demo)** "Show used listings for UPC 000000000017 under $200."
- **(demo)** "Give me the full description of item 900000001."
- **(demo)** "What do I have listed right now?"
- "Find Buy Now listings for a new Glock 19 under $550 and give me the median price."
- "How many bids does item 1234567890 have, and when does it end?"
- With writes enabled: "Drop the Buy Now price on item 900000001 to $179. Preview it first."

Notes: sandbox unless `GUNBROKER_ENV=production`. Listing changes are preview-first, and
`edit_listing` can change only price, quantity, description, SKU, UPC, part number and offers.

## distributor-feed: who has it and what changed?

- **(demo)** "Which distributor has UPC 000000000017 in stock, and how many?"
- **(demo)** "Search the feeds for 9mm ammo that is in stock."
- **(demo)** "What changed in the example-wholesale feed since yesterday? Anything back in stock?"
- **(demo)** "What are MSRP and MAP on SKU EW-1001?"
- **(demo)** "Which feeds are loaded, and when?"
- "Load today's feed from our main distributor, then tell me what dropped out of stock."
- Staff-only, with `DISTRIBUTOR_FEED_SHOW_COST=1`: "Which distributor is cheapest for UPC
  000000000017?"

Notes: dealer cost is hidden unless the operator opts in. Never connect a cost-enabled server
to a customer-facing assistant.

## Across servers

These need more than one server connected to the same client:

- **(demo)** "Do we have a Demo 1 pistol in the book? If not, who has one in stock, and what
  are they going for on GunBroker?"
- **(demo)** "A customer near 00105 is buying UPC 000000000017. Which distributor can ship it,
  and which FFLs near the customer can receive it?"
