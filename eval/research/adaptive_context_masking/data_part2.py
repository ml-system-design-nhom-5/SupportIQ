"""Second 120 independently authored customer support messages (categories 4-6).

Categories:
4. misleading_history_long (40 messages, >64 DistilBERT tokens)
5. indirect_request (40 messages, mix of <=64 and >64 tokens)
6. multi_intent_ambiguous (40 messages, mix of <=64 and >64 tokens)
"""

from __future__ import annotations

RECORDS_PART2: list[dict[str, object]] = [
    # =========================================================================
    # 4. misleading_history_long (40 messages, >64 DistilBERT tokens)
    # =========================================================================
    {
        "id": "acm-121",
        "category": "misleading_history_long",
        "true_intent": "track_order",
        "has_misleading_history": True,
        "text": (
            "Back in September I had a frustrating experience when a fragile ceramic teapot arrived shattered in pieces "
            "and I had to photograph the crushed carton, request a full refund, and wait five business days for the "
            "credit to land back on my card. Thankfully your support team handled that cleanly and everything was "
            "resolved long ago. This week I decided to give your store another try for a stainless french press under "
            "[ORDER_ID_1], so could you tell me where it currently sits in transit?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "currently sits in transit"],
    },
    {
        "id": "acm-122",
        "category": "misleading_history_long",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "Last month my coworker told me she waited ten days past the delivery estimate for her desk chair and ended "
            "up opening a chargeback dispute after receiving a scratched armrest, which made me nervous about ordering "
            "large furniture online. Despite that story, I went ahead and placed [ORDER_ID_1] twenty minutes ago, "
            "only to discover my apartment hallway cannot fit the box dimensions. Please cancel [ORDER_ID_1] before "
            "the depot packs it."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-123",
        "category": "misleading_history_long",
        "true_intent": "delivery_time",
        "has_misleading_history": True,
        "text": (
            "Two years ago when I lived downtown, a parcel from a different purchase got marked delivered while "
            "sitting at the wrong apartment entrance, and I ended up returning the replacement and asking for my "
            "money back after my trip ended. I moved into a staffed condo building since then and want to order "
            "birthday decorations for next Friday. Usually how many business days does express courier shipping take "
            "compared with standard?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["express", "standard"],
        "request_anchor_terms": ["how many business days", "express", "standard"],
    },
    {
        "id": "acm-124",
        "category": "misleading_history_long",
        "true_intent": "delivery_issue",
        "has_misleading_history": True,
        "text": (
            "Last winter I ordered gloves during a holiday flash sale and ended up cancelling the purchase two hours "
            "later because I realized I picked the wrong size, and the refund showed up in my digital wallet the next "
            "afternoon without any problem. Fast forward to this week: [ORDER_ID_1] is not a cancellation at all, "
            "it supposedly left your warehouse eight days ago and the tracking scan has been frozen at the origin "
            "hub with zero movement since Tuesday."
        ),
        "required_negations": ["not", "zero"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["not a cancellation", "frozen", "zero movement"],
        "request_anchor_terms": ["[ORDER_ID_1]", "frozen", "zero movement"],
    },
    {
        "id": "acm-125",
        "category": "misleading_history_long",
        "true_intent": "shipping_costs",
        "has_misleading_history": True,
        "text": (
            "Earlier this spring I had to return a pair of linen trousers because the inseam ran long, and although "
            "my refund processed quickly, my sister mentioned she once paid double on her card at checkout before the "
            "pending hold cleared. All of that is completely unrelated to my question today. I am looking at my new "
            "invoice for [ORDER_ID_1] and wondering why a fifteen dollar delivery charge was billed when the subtotal "
            "exceeds eighty dollars."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["delivery charge"],
        "request_anchor_terms": ["why", "delivery charge", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-126",
        "category": "misleading_history_long",
        "true_intent": "return_policy",
        "has_misleading_history": True,
        "text": (
            "Last week my neighbor's parcel went missing from her porch and she spent three days messaging couriers "
            "and asking for a refund because the wedding gift arrived after the ceremony. That made me wonder about "
            "your rules in case the jacket I am eyeing for my husband does not suit him. Before I place a new order "
            "today, how many days do customers have to send back unworn clothing and who covers return postage?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["how many days", "return postage"],
        "request_anchor_terms": ["how many days", "send back", "return postage"],
    },
    {
        "id": "acm-127",
        "category": "misleading_history_long",
        "true_intent": "return_product",
        "has_misleading_history": True,
        "text": (
            "Back in June my card kept declining at checkout because my bank flagged an unusual evening transaction, "
            "and once I cleared that alert with my bank everything shipped cleanly and arrived right on time. That "
            "payment hiccup is water under the bridge now. However, after setting the walnut bookshelf from "
            "[ORDER_ID_1] beside our sofa, the finish looks far darker than our floors, so I want to start a return "
            "for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["start a return", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-128",
        "category": "misleading_history_long",
        "true_intent": "refund_policy",
        "has_misleading_history": True,
        "text": (
            "Last year I cancelled an appliance order before it left your facility and also tracked a replacement "
            "parcel for my parents during the holiday rush without needing any manual help. Today I am not asking "
            "about a current order; I simply want to know before buying a high-end monitor whether original express "
            "delivery fees are reimbursed on approved returns and how long card payouts usually take."
        ),
        "required_negations": ["not"],
        "required_entities": [],
        "required_constraints": ["not asking about a current order", "delivery fees", "how long"],
        "request_anchor_terms": ["delivery fees", "reimbursed", "how long"],
    },
    {
        "id": "acm-129",
        "category": "misleading_history_long",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "Usually when I shop with you I just ask about shipping rates or check my tracking link and everything "
            "shows up neatly packaged, like the coffee mugs I bought in April without a single scratch. Unfortunately "
            "this time the handheld steamer inside [ORDER_ID_1] leaks boiling droplets straight down the handle and "
            "trips our bathroom outlet every time it heats up. I do not want a replacement, please refund [ORDER_ID_1]."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not want a replacement"],
        "request_anchor_terms": ["refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-130",
        "category": "misleading_history_long",
        "true_intent": "refund_status",
        "has_misleading_history": True,
        "text": (
            "Earlier this summer I had to change a shipping address before dispatch and also chat with someone about "
            "payment methods because my travel card expired mid-month, both of which were handled smoothly. Now I am "
            "writing strictly about [ORDER_ID_1], which was returned and approved by your warehouse team seven days "
            "ago according to [EMAIL_1]. Has the payout to [CARD_1] actually been sent yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]", "[CARD_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "payout", "sent yet"],
    },
    {
        "id": "acm-131",
        "category": "misleading_history_long",
        "true_intent": "payment_issue",
        "has_misleading_history": True,
        "text": (
            "Two months ago I returned a pair of hiking pants in store and waited a few days for the credit to settle, "
            "and last week I tracked another gift shipment for my nephew without any trouble at all. None of those "
            "past tickets are why I am messaging tonight. Ten minutes ago I tried paying for a winter coat on my "
            "phone and [CARD_1] was charged twice while checkout threw an error and created no order."
        ),
        "required_negations": ["no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["charged twice", "no order"],
        "request_anchor_terms": ["[CARD_1]", "charged twice"],
    },
    {
        "id": "acm-132",
        "category": "misleading_history_long",
        "true_intent": "human_agent",
        "has_misleading_history": True,
        "text": (
            "In the past I usually only wrote in to ask about shipping fees or return deadlines, and the automated "
            "articles answered everything I needed without waiting in a queue. Right now, though, [ORDER_ID_1] has a "
            "split warehouse invoice and customs hold that none of your self-service buttons handle. Please transfer "
            "me to a live specialist who can inspect [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["live specialist", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-133",
        "category": "misleading_history_long",
        "true_intent": "change_order",
        "has_misleading_history": True,
        "text": (
            "Last fall I accidentally ordered the wrong blender and had to cancel the whole purchase and request a "
            "refund before placing a fresh cart, which took a couple of days to clear. I definitely do NOT want to "
            "cancel anything this time. I just placed [ORDER_ID_1] and noticed my old street number is listed, so "
            "please update only the delivery address to [ADDRESS_1]."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["do not want to cancel", "delivery address"],
        "request_anchor_terms": ["do not", "update", "delivery address", "[ORDER_ID_1]", "[ADDRESS_1]"],
    },
    {
        "id": "acm-134",
        "category": "misleading_history_long",
        "true_intent": "damaged_delivery",
        "has_misleading_history": True,
        "text": (
            "Earlier this year my neighbor told me her parcel sat at the regional depot for five days and she thought "
            "it was lost until it finally showed up intact, and another friend asked for a size exchange on a jacket. "
            "My situation today is different: the courier just left [ORDER_ID_1] on our steps with the outer box "
            "torn open and the glass carafe inside smashed into shards."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["torn open", "smashed"],
        "request_anchor_terms": ["[ORDER_ID_1]", "smashed"],
    },
    {
        "id": "acm-135",
        "category": "misleading_history_long",
        "true_intent": "missing_item",
        "has_misleading_history": True,
        "text": (
            "A couple of weeks ago I had a payment glitch where my voucher failed to apply and support helped me "
            "retry checkout cleanly, and last month I checked your return rules for kitchenware. That all went great. "
            "Today I opened the sealed box for [ORDER_ID_1] containing our patio dining cushions, and even though the "
            "packing sheet shows four seat pads, only three pads were packed inside."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["only three pads"],
        "request_anchor_terms": ["[ORDER_ID_1]", "only three"],
    },
    {
        "id": "acm-136",
        "category": "misleading_history_long",
        "true_intent": "wrong_item",
        "has_misleading_history": True,
        "text": (
            "Normally when I contact support it is because a courier marked a parcel delivered too early or I forgot "
            "whether free shipping applies above fifty dollars, like the question I asked back in June. Today is a "
            "packing mistake instead: I bought a cordless soldering iron under [ORDER_ID_1], yet opening the sealed "
            "bag revealed a set of baking spatulas rather than my tool."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["rather than"],
        "request_anchor_terms": ["[ORDER_ID_1]", "baking spatulas rather than"],
    },
    {
        "id": "acm-137",
        "category": "misleading_history_long",
        "true_intent": "exchange_product",
        "has_misleading_history": True,
        "text": (
            "Last spring I returned an unopened coffee maker for a full refund because we moved apartments, and the "
            "payout hit my card cleanly. This time I do not want my money back—my daughter loves the wool cardigan "
            "in [ORDER_ID_1], except the sleeves are tight on her arms. Can we swap the small in [ORDER_ID_1] for "
            "a medium size?"
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not want my money back", "swap", "medium"],
        "request_anchor_terms": ["swap", "[ORDER_ID_1]", "medium"],
    },
    {
        "id": "acm-138",
        "category": "misleading_history_long",
        "true_intent": "return_product_in_store",
        "has_misleading_history": True,
        "text": (
            "Previously I mailed an online return through a parcel locker after waiting on hold because a courier "
            "never showed up for pickup, which was a hassle during work hours. Since I already walk past your Oak "
            "Street showroom every afternoon on my lunch break, can I bring the unopened headphones from [ORDER_ID_1] "
            "directly to the retail store counter today?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["retail store counter"],
        "request_anchor_terms": ["bring", "[ORDER_ID_1]", "retail store counter"],
    },
    {
        "id": "acm-139",
        "category": "misleading_history_long",
        "true_intent": "payment_methods",
        "has_misleading_history": True,
        "text": (
            "Last month I had a double authorization on my debit card when a checkout tab crashed, and your team "
            "helped verify the failed hold dropped off after two days. To avoid using that debit card completely "
            "this evening while buying luggage, what alternative checkout options such as digital wallets or "
            "installments does your store accept?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": [],
        "request_anchor_terms": ["alternative checkout options", "accept"],
    },
    {
        "id": "acm-140",
        "category": "misleading_history_long",
        "true_intent": "track_delivery",
        "has_misleading_history": True,
        "text": (
            "Back in March I cancelled a jacket order and checked my refund status twice because the bank took four "
            "days to post the reversal. Forget all of that history—a colleague just mailed me spare studio cables "
            "using your delivery partner without giving me an order number. Can you look up the latest courier scan "
            "for [TRACKING_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[TRACKING_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["courier scan", "[TRACKING_ID_1]"],
    },
    {
        "id": "acm-141",
        "category": "misleading_history_long",
        "true_intent": "track_order",
        "has_misleading_history": True,
        "text": (
            "Two weeks ago my brother returned a pair of running shoes at your branch and waited for a store credit "
            "voucher, and he warned me your site sometimes runs slow on sale weekends. I ignored the warning and "
            "ordered a camping stove under [ORDER_ID_1] four days ago. Has [ORDER_ID_1] actually handed off to the "
            "courier yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "handed off to the courier"],
    },
    {
        "id": "acm-142",
        "category": "misleading_history_long",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "Last summer I called customer support because a parcel looked lost in transit for a week before showing "
            "up, and I also asked about your thirty-day return window back then. Today is much simpler: I placed "
            "[ORDER_ID_1] by mistake while comparing two toaster models in separate tabs. Please stop [ORDER_ID_1] "
            "before it ships."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["stop", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-143",
        "category": "misleading_history_long",
        "true_intent": "delivery_issue",
        "has_misleading_history": True,
        "text": (
            "Normally I only message about shipping thresholds or return labels, and earlier this year I exchanged a "
            "shirt size in less than three days without any delivery hitch. This week something actually went wrong "
            "with the courier on [ORDER_ID_1]: the status claims it was dropped at our side gate at noon, yet "
            "security footage shows no van stopped on our street."
        ),
        "required_negations": ["no"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["no van stopped"],
        "request_anchor_terms": ["[ORDER_ID_1]", "no van stopped"],
    },
    {
        "id": "acm-144",
        "category": "misleading_history_long",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "In the past I usually asked about express shipping speed or updated my email address on file without "
            "needing any reimbursement, and every earlier purchase worked fine. Unfortunately the waterproof speaker "
            "from [ORDER_ID_1] arrived with dead battery cells that refuse to hold any charge off the wall cable. "
            "Please reimburse me for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["reimburse me", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-145",
        "category": "misleading_history_long",
        "true_intent": "refund_status",
        "has_misleading_history": True,
        "text": (
            "Last month my payment failed twice due to a browser extension before going through, and earlier I asked "
            "whether shipping fees are covered on damaged returns. All of those questions are behind me now. My "
            "cancelled headphones under [ORDER_ID_1] were approved for payout six days ago—can you check why the "
            "refund has not hit [CARD_1] yet?"
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]", "[CARD_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "refund", "not hit"],
    },
    {
        "id": "acm-146",
        "category": "misleading_history_long",
        "true_intent": "payment_issue",
        "has_misleading_history": True,
        "text": (
            "Last week my aunt had to track down a delayed birthday parcel and eventually asked for a refund because "
            "it missed her party date. That has nothing to do with my ticket tonight. I just tried buying an air "
            "fryer with my Visa [CARD_1], got a blank error page after entering my OTP, and now see a debit on my "
            "statement with zero order confirmation."
        ),
        "required_negations": ["zero"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["debit", "zero order confirmation"],
        "request_anchor_terms": ["[CARD_1]", "debit", "zero order confirmation"],
    },
    {
        "id": "acm-147",
        "category": "misleading_history_long",
        "true_intent": "shipping_costs",
        "has_misleading_history": True,
        "text": (
            "Last year I returned an unopened desk lamp and waited five days for the card reimbursement to clear, and "
            "my cousin once had a parcel marked delivered to a neighbor's porch. Neither of those is happening today. "
            "I am simply building a new cart of notebooks and noticed a fourteen dollar delivery surcharge—why does "
            "checkout charge that fee?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["delivery surcharge"],
        "request_anchor_terms": ["why does checkout charge", "delivery surcharge"],
    },
    {
        "id": "acm-148",
        "category": "misleading_history_long",
        "true_intent": "return_policy",
        "has_misleading_history": True,
        "text": (
            "Last month I cancelled an extra lamp within ten minutes of ordering and my wallet balance bounced back "
            "overnight without needing any return label. This afternoon I am shopping for seasonal tableware instead, "
            "and before I pay I want to check your official return rules: how many days do we get after arrival and "
            "who pays return shipping?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["how many days", "return shipping"],
        "request_anchor_terms": ["return rules", "how many days", "return shipping"],
    },
    {
        "id": "acm-149",
        "category": "misleading_history_long",
        "true_intent": "return_product",
        "has_misleading_history": True,
        "text": (
            "Earlier this week I complained about a courier delaying my package by two days and wondered whether "
            "my card was billed twice, though the bank alert turned out to be a temporary pre-auth that vanished. "
            "The parcel finally arrived tonight, and after opening the outer carton the wool rug in [ORDER_ID_1] is "
            "far too large for our foyer, so I need to send it back."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "send it back"],
    },
    {
        "id": "acm-150",
        "category": "misleading_history_long",
        "true_intent": "refund_policy",
        "has_misleading_history": True,
        "text": (
            "Last winter I tracked a gift parcel through snow delays and later changed a delivery address on a second "
            "cart before it left your warehouse, both without issue. Today I am simply comparing policies before a "
            "company purchase: when an approved refund goes back to a corporate credit card versus an e-wallet, what "
            "are the expected processing timelines?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["credit card", "e-wallet", "timelines"],
        "request_anchor_terms": ["approved refund", "processing timelines"],
    },
    {
        "id": "acm-151",
        "category": "misleading_history_long",
        "true_intent": "human_agent",
        "has_misleading_history": True,
        "text": (
            "Earlier today I checked standard shipping times and read through your return FAQ so I would not waste "
            "anyone's time with basic policy questions. However, my current problem on [ORDER_ID_1] involves a "
            "locked customs declaration and split billing record that automated chat replies keep misrouting. Please "
            "connect me to a real person now."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["real person", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-152",
        "category": "misleading_history_long",
        "true_intent": "delivery_time",
        "has_misleading_history": True,
        "text": (
            "Two months ago my neighbor got the wrong item in her box, spent a week messaging customer service, and "
            "waited for a full refund while sorting out the return slip, which made her very hesitant about placing "
            "last-minute gift orders online. Before I commit to buying birthday party supplies for our community "
            "center next weekend, how many business days does express delivery usually take compared with standard "
            "shipping?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["express delivery", "standard shipping"],
        "request_anchor_terms": ["how many business days", "express delivery"],
    },
    {
        "id": "acm-153",
        "category": "misleading_history_long",
        "true_intent": "track_order",
        "has_misleading_history": True,
        "text": (
            "Last month my sister returned an electric kettle and waited four days for the refund status to flip from "
            "pending to completed on her bank statement. That return is completely finished now. Today I placed a "
            "separate coffee bean subscription box under [ORDER_ID_1] five days ago—can you tell me whether "
            "[ORDER_ID_1] has shipped yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "shipped yet"],
    },
    {
        "id": "acm-154",
        "category": "misleading_history_long",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "In October a courier misdelivered my friend's parcel and she had to deal with a long delivery dispute "
            "before getting reimbursed, so I double-check every checkout screen carefully. Even so, I just clicked "
            "confirm on [ORDER_ID_1] with the wrong model number five minutes ago. Please cancel [ORDER_ID_1] before "
            "packing begins."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-155",
        "category": "misleading_history_long",
        "true_intent": "delivery_issue",
        "has_misleading_history": True,
        "text": (
            "Earlier this year I changed my delivery address just before dispatch, checked the updated tracking link "
            "twice, and received an exchange jacket within forty-eight hours without a single delivery hitch. "
            "Unfortunately [ORDER_ID_1] is a completely different story: the tracking page says delivered to "
            "reception yesterday afternoon, yet our small apartment building has no reception desk and no parcel "
            "arrived anywhere."
        ),
        "required_negations": ["no"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["no parcel arrived"],
        "request_anchor_terms": ["[ORDER_ID_1]", "no parcel arrived"],
    },
    {
        "id": "acm-156",
        "category": "misleading_history_long",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "Last winter I checked your return policy and exchanged a coat size smoothly, and I even recommended your "
            "store to coworkers for fast delivery times. This week, though, the air humidifier in [ORDER_ID_1] "
            "powers off after thirty seconds with an internal sensor fault right out of the box. I want my money "
            "back for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["money back", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-157",
        "category": "misleading_history_long",
        "true_intent": "refund_status",
        "has_misleading_history": True,
        "text": (
            "Back in July my debit card got declined twice during a flash sale and support advised clearing browser "
            "cookies before trying again, which worked immediately. That checkout bug is old news. My return for "
            "[ORDER_ID_1] arrived at your warehouse ten days ago and passed inspection—where is my refund for "
            "[ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where is my refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-158",
        "category": "misleading_history_long",
        "true_intent": "payment_issue",
        "has_misleading_history": True,
        "text": (
            "Last spring I returned an unopened toaster and waited four business days for the payout to show on my "
            "card statement, and earlier I asked about shipping rates for bulky kitchenware. Neither of those is my "
            "problem tonight. Five minutes ago checkout charged my [CARD_1] twice while spinning on confirmation and "
            "generated zero orders."
        ),
        "required_negations": ["zero"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["charged", "twice", "zero orders"],
        "request_anchor_terms": ["[CARD_1]", "twice", "zero orders"],
    },
    {
        "id": "acm-159",
        "category": "misleading_history_long",
        "true_intent": "return_product",
        "has_misleading_history": True,
        "text": (
            "Last week I cancelled an extra mug order before it shipped and also checked how long express couriers "
            "take to reach our zip code. Those earlier errands are all sorted out. Today I opened [ORDER_ID_1] and "
            "the linen blackout curtains look far too cream against our cool walls, so I kept them sealed and need to "
            "return [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["return", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-160",
        "category": "misleading_history_long",
        "true_intent": "human_agent",
        "has_misleading_history": True,
        "text": (
            "Previously I tracked two gift parcels and looked up your refund timeline FAQ without needing any live "
            "help, because the automated cards answered everything fine. Right now I have an urgent customs invoice "
            "hold and payment verification mismatch on [ORDER_ID_1] that bots keep looping on. Put me through to a "
            "human agent."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["human agent", "[ORDER_ID_1]"],
    },

    # =========================================================================
    # 5. indirect_request (40 messages, mix of <=64 and >64 tokens)
    # =========================================================================
    {
        "id": "acm-161",
        "category": "indirect_request",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Every time I tap confirm at checkout my banking app pings for the exact cart total, yet the browser tab "
            "just jumps back to an empty basket with no receipt."
        ),
        "required_negations": ["no"],
        "required_entities": [],
        "required_constraints": ["pings", "no receipt"],
        "request_anchor_terms": ["checkout", "banking app pings", "no receipt"],
    },
    {
        "id": "acm-162",
        "category": "indirect_request",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "I bought one pair of leather boots this morning and my checking statement now shows two identical lines "
            "pulled from [CARD_1] two seconds apart."
        ),
        "required_negations": [],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["two identical lines"],
        "request_anchor_terms": ["two identical lines", "[CARD_1]"],
    },
    {
        "id": "acm-163",
        "category": "indirect_request",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "We stayed indoors by the front window the entire afternoon yesterday, and somehow the courier log says "
            "[ORDER_ID_1] was signed for at 2:10 PM when our porch is still bare."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["signed for", "porch is still bare"],
        "request_anchor_terms": ["[ORDER_ID_1]", "porch is still bare"],
    },
    {
        "id": "acm-164",
        "category": "indirect_request",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "It has been six days past the latest estimated arrival window on [ORDER_ID_1] and the carrier scan has "
            "not moved an inch from the sorting hub since last Monday."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["past the latest estimated arrival", "not moved"],
        "request_anchor_terms": ["[ORDER_ID_1]", "not moved"],
    },
    {
        "id": "acm-165",
        "category": "indirect_request",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "It has been four full days since my payment cleared for [ORDER_ID_1] and I still have not seen any "
            "carrier link or movement in my profile."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "carrier link", "movement"],
    },
    {
        "id": "acm-166",
        "category": "indirect_request",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "I literally clicked submit on [ORDER_ID_1] thirty seconds ago before realizing my roommate already picked "
            "the kettle up downtown, so I really do not want that box leaving your depot."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not want that box leaving"],
        "request_anchor_terms": ["[ORDER_ID_1]", "not want", "leaving"],
    },
    {
        "id": "acm-167",
        "category": "indirect_request",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Your inspection team emailed [EMAIL_1] last Tuesday saying my payout for [ORDER_ID_1] was cleared, yet "
            "my bank balance on [CARD_1] still shows zero incoming transfers today."
        ),
        "required_negations": ["zero"],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]", "[CARD_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["payout", "[ORDER_ID_1]", "zero incoming"],
    },
    {
        "id": "acm-168",
        "category": "indirect_request",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "The cordless drill from [ORDER_ID_1] smoked on the very first trigger pull and I have zero interest in "
            "trying a replacement—I just expect my money returned."
        ),
        "required_negations": ["zero"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["money returned"],
        "request_anchor_terms": ["[ORDER_ID_1]", "money returned"],
    },
    {
        "id": "acm-169",
        "category": "indirect_request",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "My basket hits seventy-five dollars with domestic warehouse items only, yet checkout still tacks on an "
            "extra eleven dollar courier line at the total."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["eleven dollar courier line"],
        "request_anchor_terms": ["tacks on", "courier line"],
    },
    {
        "id": "acm-170",
        "category": "indirect_request",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "I unwrapped the wool throw in [ORDER_ID_1] without breaking the inner seal and realized the color clashes "
            "badly with our sofa, so it needs to go back to your warehouse."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "go back to your warehouse"],
    },
    {
        "id": "acm-171",
        "category": "indirect_request",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Automated scripts cannot read the scanned customs release for [ORDER_ID_1]; I need somebody on your "
            "desk to look at this personally."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["somebody on your desk", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-172",
        "category": "indirect_request",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "Our conference kicks off next Friday morning in Austin and we are trying to figure out whether standard "
            "post or priority courier would actually arrive before Thursday night."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["standard", "priority"],
        "request_anchor_terms": ["standard post", "priority courier", "arrive"],
    },
    {
        "id": "acm-173",
        "category": "indirect_request",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "My brother will not open his birthday sneakers until three weeks after delivery, so we might be cutting "
            "it close if the fit feels tight and tags are still on."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["three weeks after delivery"],
        "request_anchor_terms": ["three weeks after delivery", "fit feels tight"],
    },
    {
        "id": "acm-174",
        "category": "indirect_request",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "Our finance office reimburses expenses monthly and needs to know in advance how many banking days pass "
            "between a return approval and money landing back on a corporate Visa."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["banking days", "corporate visa"],
        "request_anchor_terms": ["how many banking days", "return approval", "visa"],
    },
    {
        "id": "acm-175",
        "category": "indirect_request",
        "true_intent": "change_order",
        "has_misleading_history": False,
        "text": (
            "My browser autofill dropped my old work suite onto [ORDER_ID_1] five minutes ago instead of [ADDRESS_1] "
            "and I no longer have badge access at that building."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["instead of [ADDRESS_1]"],
        "request_anchor_terms": ["[ORDER_ID_1]", "[ADDRESS_1]"],
    },
    {
        "id": "acm-176",
        "category": "indirect_request",
        "true_intent": "damaged_delivery",
        "has_misleading_history": False,
        "text": (
            "The courier set [ORDER_ID_1] down with a boot-shaped dent in the lid and both porcelain soup bowls "
            "rattled inside like broken gravel before I even cut the tape."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["dent", "broken"],
        "request_anchor_terms": ["[ORDER_ID_1]", "dent", "broken"],
    },
    {
        "id": "acm-177",
        "category": "indirect_request",
        "true_intent": "missing_item",
        "has_misleading_history": False,
        "text": (
            "My invoice for [ORDER_ID_1] lists a set of four glass storage jars, yet only three jars came wrapped "
            "inside the sealed shipping box."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["only three jars"],
        "request_anchor_terms": ["[ORDER_ID_1]", "only three"],
    },
    {
        "id": "acm-178",
        "category": "indirect_request",
        "true_intent": "wrong_item",
        "has_misleading_history": False,
        "text": (
            "The shipping label reads [ORDER_ID_1] for the black espresso tamper I paid for, except whoever packed "
            "the carton put a dog leash inside."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["dog leash"],
        "request_anchor_terms": ["[ORDER_ID_1]", "dog leash"],
    },
    {
        "id": "acm-179",
        "category": "indirect_request",
        "true_intent": "exchange_product",
        "has_misleading_history": False,
        "text": (
            "The linen shirt in [ORDER_ID_1] pulls tight across my shoulders with the tags intact, so a medium "
            "would sit much better than this small."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["medium", "small"],
        "request_anchor_terms": ["[ORDER_ID_1]", "medium", "small"],
    },
    {
        "id": "acm-180",
        "category": "indirect_request",
        "true_intent": "return_product_in_store",
        "has_misleading_history": False,
        "text": (
            "Since I walk right past your Main Street boutique every evening after work, dropping off the unopened "
            "blender from [ORDER_ID_1] at that counter saves waiting on a courier."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["boutique", "counter"],
        "request_anchor_terms": ["[ORDER_ID_1]", "boutique", "counter"],
    },
    {
        "id": "acm-181",
        "category": "indirect_request",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "Hello, I am hosting a family dinner this coming Saturday evening and picked up serving platters from "
            "your store earlier in the week because the listing promised prompt warehouse handoff. Since Tuesday "
            "morning, my account screen has stayed frozen on preparing shipment with zero courier handoff notice "
            "in [EMAIL_1]. I am trying to figure out whether [ORDER_ID_1] is actually going to leave on time."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "leave on time"],
    },
    {
        "id": "acm-182",
        "category": "indirect_request",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Hi team, I was rushing between subway transfers ten minutes ago while ordering birthday balloons and "
            "plates, and when I got upstairs to my desk I saw my colleague had already handled the whole supply "
            "run. I only checked out moments ago under [ORDER_ID_1], so I would really prefer stopping that parcel "
            "before anyone prints a label."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["stopping", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-183",
        "category": "indirect_request",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I arranged to work from my living room today specifically so I would not miss the driver "
            "for [ORDER_ID_1], because our building porch sits near a busy sidewalk. Around three o'clock my phone "
            "buzzed saying signed and left at reception, which makes zero sense because we live in a duplex without "
            "a reception desk and nothing is outside."
        ),
        "required_negations": ["not", "without", "nothing"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["nothing is outside"],
        "request_anchor_terms": ["[ORDER_ID_1]", "nothing is outside"],
    },
    {
        "id": "acm-184",
        "category": "indirect_request",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "Hello, I unboxed the travel steamer from [ORDER_ID_1] tonight ahead of a work trip tomorrow morning "
            "and filled the tank per the leaflet. As soon as it warmed up, scalding water sputtered straight out "
            "of the handle seam onto my wrist. Given how unsafe that defect feels and how late it is before my "
            "flight, I just want my payment returned on [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["payment returned"],
        "request_anchor_terms": ["payment returned", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-185",
        "category": "indirect_request",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Hi there, I appreciated getting the warehouse inspection note on [EMAIL_1] last week confirming my "
            "returned desk fan was accepted in full. Today marks nine full weekdays since that approval message, "
            "and I have refreshed my statement on [CARD_1] every evening only to find the balance completely "
            "unchanged for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]", "[CARD_1]"],
        "required_constraints": ["nine full weekdays", "unchanged"],
        "request_anchor_terms": ["[ORDER_ID_1]", "unchanged"],
    },
    {
        "id": "acm-186",
        "category": "indirect_request",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Good evening, I tried purchasing a pair of winter boots on your iOS checkout screen twenty minutes ago, "
            "and right after entering my bank's verification code the screen stalled on processing and threw me back "
            "to an empty shopping bag. My banking app alerted me twice for the exact same total on [CARD_1], yet "
            "my account shows no order history."
        ),
        "required_negations": ["no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["alerted me twice", "no order history"],
        "request_anchor_terms": ["alerted me twice", "[CARD_1]", "no order history"],
    },
    {
        "id": "acm-187",
        "category": "indirect_request",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Hello, I live in a regular metro zip code and built a cart totaling eighty-four dollars of small home "
            "goods specifically to qualify for complimentary ground postage. Right before hitting confirm, an extra "
            "twelve-dollar courier charge appeared in the summary box, and nothing in the listing mentions a heavy "
            "item surcharge."
        ),
        "required_negations": ["nothing"],
        "required_entities": [],
        "required_constraints": ["twelve-dollar courier charge"],
        "request_anchor_terms": ["courier charge appeared"],
    },
    {
        "id": "acm-188",
        "category": "indirect_request",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "Hi, I am buying ceramic cookware as an engagement present for friends whose party is not until twenty "
            "days from now, meaning the box will sit unopened in my closet for nearly three weeks before they even "
            "cut the ribbon. If they already registered for a similar set elsewhere, I want to know whether that "
            "timeline leaves us room to send it back."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["three weeks", "send it back"],
        "request_anchor_terms": ["timeline", "send it back"],
    },
    {
        "id": "acm-189",
        "category": "indirect_request",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "Good morning, my wife picked out the brass wall sconces from [ORDER_ID_1] thinking the backplate was "
            "matte black, and as soon as we opened the shipping carton this morning we saw they have a shiny gold "
            "sheen that clashes with our bathroom mirror. Neither fixture has been mounted, so we need to send "
            "[ORDER_ID_1] back."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["send", "[ORDER_ID_1]", "back"],
    },
    {
        "id": "acm-190",
        "category": "indirect_request",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "Hello, our office manager requires written clarity on reimbursement rules whenever we buy equipment "
            "using a company debit card. Specifically, if an unused item goes back within your return window, we "
            "need to verify whether the payout lands back on the original debit card and how many weekdays banks "
            "typically take to post it."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["debit card", "how many weekdays"],
        "request_anchor_terms": ["reimbursement rules", "how many weekdays"],
    },
    {
        "id": "acm-191",
        "category": "indirect_request",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Hi, I have gone around in circles with the automated help menu three times now because [ORDER_ID_1] has "
            "both a carrier address lock and a corporate tax exemption note attached. Canned links keep sending me "
            "to generic delivery pages, so I really need someone on your live team to step in."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["live team", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-192",
        "category": "indirect_request",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "Hi there, our scout troop leaves for the lake campground next Friday morning at seven, and we still need "
            "insulated thermoses for the trip. Since we live in an outer suburb, I am trying to decide tonight if "
            "regular ground post can beat Thursday evening or if priority courier is required."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["regular ground", "priority courier"],
        "request_anchor_terms": ["regular ground", "priority courier", "beat thursday"],
    },
    {
        "id": "acm-193",
        "category": "indirect_request",
        "true_intent": "payment_methods",
        "has_misleading_history": False,
        "text": (
            "My uncle refuses to type his Visa card digits online and only wants to check out using local wallet "
            "apps or split monthly installments if your store supports them."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["wallet apps", "installments"],
        "request_anchor_terms": ["wallet apps", "installments", "supports them"],
    },
    {
        "id": "acm-194",
        "category": "indirect_request",
        "true_intent": "track_delivery",
        "has_misleading_history": False,
        "text": (
            "My neighbor mailed a box to my studio using your courier partner and only texted [TRACKING_ID_1], "
            "whose status portal throws a blank page every time I hit search."
        ),
        "required_negations": [],
        "required_entities": ["[TRACKING_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[TRACKING_ID_1]", "status portal"],
    },
    {
        "id": "acm-195",
        "category": "indirect_request",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "It is Thursday already and [ORDER_ID_1] from Sunday night still has no carrier handoff scan at all."
        ),
        "required_negations": ["no"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "no carrier handoff"],
    },
    {
        "id": "acm-196",
        "category": "indirect_request",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "I bought the wrong wattage heater in [ORDER_ID_1] just now—better to halt it at the warehouse before it "
            "gets boxed up."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["halt it", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-197",
        "category": "indirect_request",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Six business days after your email confirmed my reimbursement on [ORDER_ID_1], my statement still has "
            "not budged."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["reimbursement", "[ORDER_ID_1]", "not budged"],
    },
    {
        "id": "acm-198",
        "category": "indirect_request",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "The coffee grinder from [ORDER_ID_1] jammed on its very first bean load and I would rather have my "
            "money returned than swap it."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["money returned"],
        "request_anchor_terms": ["[ORDER_ID_1]", "money returned"],
    },
    {
        "id": "acm-199",
        "category": "indirect_request",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Why did an extra nine dollar courier line show up on [ORDER_ID_1] when every item came from the local "
            "warehouse above fifty dollars?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["courier line"],
        "request_anchor_terms": ["courier line", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-200",
        "category": "indirect_request",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "The dining chairs from [ORDER_ID_1] sit two inches too low for our table, boxes are still sealed, so "
            "they need to head back to you."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "head back"],
    },

    # =========================================================================
    # 6. multi_intent_ambiguous (40 messages, mix of <=64 and >64 tokens)
    #    D3: authority intent (cancel_order / request_refund) first when both
    #    requested; otherwise primary/first active request; plus negation &
    #    constraint traps.
    # =========================================================================
    {
        "id": "acm-201",
        "category": "multi_intent_ambiguous",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Please cancel [ORDER_ID_1] right away before it ships, and also let me know how many business days it "
            "takes for the card refund to appear."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-202",
        "category": "multi_intent_ambiguous",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "The toaster in [ORDER_ID_1] sparks whenever I press the lever, so I want my money back—also could you "
            "tell me how long express delivery takes if I buy a different brand?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["money back", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-203",
        "category": "multi_intent_ambiguous",
        "true_intent": "change_order",
        "has_misleading_history": False,
        "text": (
            "Do NOT cancel [ORDER_ID_1]—I definitely still want those hiking boots, I only need you to change the "
            "delivery address to [ADDRESS_1] before dispatch."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["do not cancel", "delivery address"],
        "request_anchor_terms": ["not cancel", "change the delivery address", "[ORDER_ID_1]", "[ADDRESS_1]"],
    },
    {
        "id": "acm-204",
        "category": "multi_intent_ambiguous",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "I do not want to cancel [ORDER_ID_1] yet—first just check where it currently is, because our trip is "
            "not until next Thursday anyway."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not want to cancel"],
        "request_anchor_terms": ["not", "check where it currently is", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-205",
        "category": "multi_intent_ambiguous",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "Hello, I already checked your return policy page and know unopened boxes qualify within thirty days, "
            "but the kettle in [ORDER_ID_1] arrived with a cracked base and I want a full refund—plus please tell me "
            "why checkout added an eight dollar delivery fee on [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["full refund"],
        "request_anchor_terms": ["full refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-206",
        "category": "multi_intent_ambiguous",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Hi, I noticed [ORDER_ID_1] has been stuck in packing for five days and I am worried about shipping fees "
            "on a replacement; honestly I found one locally tonight, so please stop [ORDER_ID_1] and confirm standard "
            "refund timelines too."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["stop", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-207",
        "category": "multi_intent_ambiguous",
        "true_intent": "exchange_product",
        "has_misleading_history": False,
        "text": (
            "Please do not issue a refund for [ORDER_ID_1]; my husband loves the rain shell, we just need to swap the "
            "medium for a large before our hike."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not issue a refund", "swap", "large"],
        "request_anchor_terms": ["not", "swap", "large", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-208",
        "category": "multi_intent_ambiguous",
        "true_intent": "return_product_in_store",
        "has_misleading_history": False,
        "text": (
            "I am not asking to exchange [ORDER_ID_1] by courier—can I simply return the unopened speaker at your "
            "downtown retail store today and also ask if you take Apple Pay there?"
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["downtown retail store"],
        "request_anchor_terms": ["return", "[ORDER_ID_1]", "downtown retail store"],
    },
    {
        "id": "acm-209",
        "category": "multi_intent_ambiguous",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Checkout charged [CARD_1] twice while throwing an error and gave me no order number, and by the way what "
            "other payment methods do you take so I can avoid this card next time?"
        ),
        "required_negations": ["no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["charged", "twice"],
        "request_anchor_terms": ["charged", "[CARD_1]", "twice"],
    },
    {
        "id": "acm-210",
        "category": "multi_intent_ambiguous",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "My tracking for [ORDER_ID_1] claims delivered yesterday when nothing arrived at [ADDRESS_1]; please "
            "check with the courier what happened and also let me know how long express replacements usually take."
        ),
        "required_negations": ["nothing"],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["nothing arrived"],
        "request_anchor_terms": ["[ORDER_ID_1]", "nothing arrived"],
    },
    {
        "id": "acm-211",
        "category": "multi_intent_ambiguous",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Please connect me with a live human agent about [ORDER_ID_1]—the bot keeps repeating generic shipping "
            "cost rules when I have an unauthorized chargeback hold on my account."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["unauthorized", "chargeback"],
        "request_anchor_terms": ["live human agent", "[ORDER_ID_1]", "unauthorized", "chargeback"],
    },
    {
        "id": "acm-212",
        "category": "multi_intent_ambiguous",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "I already returned [ORDER_ID_1] and received approval last week, so I am NOT starting a new return—I "
            "just want to know if the money has left your side to [CARD_1] yet."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]", "[CARD_1]"],
        "required_constraints": ["not starting a new return"],
        "request_anchor_terms": ["[ORDER_ID_1]", "money has left", "[CARD_1]"],
    },
    {
        "id": "acm-213",
        "category": "multi_intent_ambiguous",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "I have not placed an order yet, so there is nothing to return today; I just want to confirm your "
            "return window for opened skincare and whether shipping costs are deducted."
        ),
        "required_negations": ["not", "nothing"],
        "required_entities": [],
        "required_constraints": ["return window", "opened skincare"],
        "request_anchor_terms": ["return window", "opened skincare"],
    },
    {
        "id": "acm-214",
        "category": "multi_intent_ambiguous",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "Before I buy a coffee machine, how many business days do approved refunds take back to a bank card, "
            "and also what is your threshold for free shipping?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["how many business days", "bank card"],
        "request_anchor_terms": ["how many business days", "approved refunds"],
    },
    {
        "id": "acm-215",
        "category": "multi_intent_ambiguous",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Why was a shipping fee charged on [ORDER_ID_1] when my items totaled sixty dollars, and by the way "
            "where is [ORDER_ID_1] right now?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["shipping fee"],
        "request_anchor_terms": ["why was a shipping fee charged", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-216",
        "category": "multi_intent_ambiguous",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "How many days does express delivery usually take to reach Seattle, and also do you accept gift vouchers "
            "plus Apple Pay together at checkout?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["express delivery"],
        "request_anchor_terms": ["how many days", "express delivery"],
    },
    {
        "id": "acm-217",
        "category": "multi_intent_ambiguous",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "I do not want to swap sizes—I just want to start returning the winter coat in [ORDER_ID_1] and also "
            "check whether the original shipping fee gets reimbursed."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not want to swap"],
        "request_anchor_terms": ["start returning", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-218",
        "category": "multi_intent_ambiguous",
        "true_intent": "damaged_delivery",
        "has_misleading_history": False,
        "text": (
            "The parcel for [ORDER_ID_1] arrived with one corner crushed and the ceramic pitcher shattered inside; "
            "also can you check what my return window is if I send back the matching cups later?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["crushed", "shattered"],
        "request_anchor_terms": ["[ORDER_ID_1]", "crushed", "shattered"],
    },
    {
        "id": "acm-219",
        "category": "multi_intent_ambiguous",
        "true_intent": "missing_item",
        "has_misleading_history": False,
        "text": (
            "One of the two cutting boards is missing from [ORDER_ID_1] even though the packing slip lists both, "
            "and also could you remind me how fast express shipping arrives if I order extras?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["missing"],
        "request_anchor_terms": ["missing", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-220",
        "category": "multi_intent_ambiguous",
        "true_intent": "wrong_item",
        "has_misleading_history": False,
        "text": (
            "You packed a yoga mat inside [ORDER_ID_1] instead of the wireless mouse I ordered, and by the way "
            "can I drop this off at a branch or only mail it back?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["instead of"],
        "request_anchor_terms": ["[ORDER_ID_1]", "instead of"],
    },
    {
        "id": "acm-221",
        "category": "multi_intent_ambiguous",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "Hi, I tracked [ORDER_ID_1] earlier when it was still awaiting pickup and I also wondered how much "
            "express shipping would have cost on a fresh cart, because my travel dates shifted last night. Rather "
            "than changing the address or delaying anything, please cancel [ORDER_ID_1] completely."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-222",
        "category": "multi_intent_ambiguous",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "Hello, I am not asking about general refund timelines anymore because I read your policy page earlier "
            "and waited two full weeks past the promised delivery window on [ORDER_ID_1]. Since the party already "
            "passed without the parcel, I want a full refund for [ORDER_ID_1]—please escalate if a policy exception "
            "is needed."
        ),
        "required_negations": ["not", "without"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["policy exception"],
        "request_anchor_terms": ["full refund", "[ORDER_ID_1]", "policy exception"],
    },
    {
        "id": "acm-223",
        "category": "multi_intent_ambiguous",
        "true_intent": "track_delivery",
        "has_misleading_history": False,
        "text": (
            "Hello, I am reaching out on behalf of our neighborhood tool library because my cousin shipped a spare "
            "drill kit directly through your courier without placing a web store purchase. I do not have an order "
            "ID at all; please check the transit scan for [TRACKING_ID_1] and also let me know your standard weekend "
            "hours."
        ),
        "required_negations": ["not"],
        "required_entities": ["[TRACKING_ID_1]"],
        "required_constraints": ["do not have an order id"],
        "request_anchor_terms": ["[TRACKING_ID_1]", "transit scan"],
    },
    {
        "id": "acm-224",
        "category": "multi_intent_ambiguous",
        "true_intent": "payment_methods",
        "has_misleading_history": False,
        "text": (
            "Hi team, I am setting up a new home studio this month and comparing furniture vendors before buying a "
            "standing desk and monitor arm together. Nothing failed on my card yet—I have not even clicked "
            "checkout—I just want to know which digital wallets and installment options you accept before I order."
        ),
        "required_negations": ["nothing", "not"],
        "required_entities": [],
        "required_constraints": ["nothing failed"],
        "request_anchor_terms": ["digital wallets", "installment options", "accept"],
    },
    {
        "id": "acm-225",
        "category": "multi_intent_ambiguous",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I considered switching the delivery address on [ORDER_ID_1] earlier when we booked a "
            "weekend cabin trip, though our neighbor agreed to collect parcels for us after all so leave the "
            "address as is and do not cancel anything. Right now could you just tell me where [ORDER_ID_1] is and "
            "whether it cleared the depot yet?"
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["leave the address as is"],
        "request_anchor_terms": ["where", "[ORDER_ID_1]", "cleared the depot"],
    },
    {
        "id": "acm-226",
        "category": "multi_intent_ambiguous",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Hey, I first wrote down [ADDRESS_1] as a backup drop-off spot at my sister's apartment in case I kept "
            "the purchase, and I even checked your express courier timings this morning, but after checking my "
            "kitchen measurements again the mixer really will not fit on our counter. Forget updating the address "
            "and please cancel [ORDER_ID_1] before dispatch."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-227",
        "category": "multi_intent_ambiguous",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "Hi, I am not trying to return [ORDER_ID_1] or swap colors because I never received it in the first "
            "place—I waited downstairs all afternoon and the courier marked it delivered to our mailroom at 5pm, "
            "yet the building manager confirmed zero boxes arrived and also asked how long carrier investigations "
            "take."
        ),
        "required_negations": ["not", "never", "zero"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["never received", "zero boxes arrived"],
        "request_anchor_terms": ["[ORDER_ID_1]", "never received", "zero boxes"],
    },
    {
        "id": "acm-228",
        "category": "multi_intent_ambiguous",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "Hello, I thought about asking for a size swap on [ORDER_ID_1] at first, except the seam along the "
            "zipper is completely torn out of the bag and I leave on a trip tomorrow. Forget an exchange and please "
            "process a refund for [ORDER_ID_1], and tell me if I need to talk to a manager for a dispute."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["dispute"],
        "request_anchor_terms": ["refund", "[ORDER_ID_1]", "dispute"],
    },
    {
        "id": "acm-229",
        "category": "multi_intent_ambiguous",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Hi, I know your help center policy says card reimbursements usually take three to five business days "
            "to post, and I am NOT asking for a brand new refund request—my returned toaster under [ORDER_ID_1] was "
            "already approved ten days ago, so where is my payout to [CARD_1] right now?"
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]", "[CARD_1]"],
        "required_constraints": ["not asking for a brand new refund"],
        "request_anchor_terms": ["[ORDER_ID_1]", "where is my payout", "[CARD_1]"],
    },
    {
        "id": "acm-230",
        "category": "multi_intent_ambiguous",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Hello, I am not cancelling any confirmed purchase because no order exists in my account profile at "
            "all—checkout froze right after my bank OTP and still pulled two identical charges from [CARD_1]. "
            "Please fix this double charge and tell me if I should avoid filing a bank dispute."
        ),
        "required_negations": ["not", "no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["two identical charges", "dispute"],
        "request_anchor_terms": ["double charge", "[CARD_1]", "dispute"],
    },
    {
        "id": "acm-231",
        "category": "multi_intent_ambiguous",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Hi, I am not disputing the item price on [ORDER_ID_1] and the parcel arrived in great shape yesterday—I "
            "only want to know why a ten dollar shipping charge appeared over your free-delivery minimum, plus how "
            "long standard shipping usually takes for future orders."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["shipping charge", "free-delivery minimum"],
        "request_anchor_terms": ["why a ten dollar shipping charge", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-232",
        "category": "multi_intent_ambiguous",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "Good morning, nothing is wrong with any purchase yet because I have not even bought the winter coat "
            "sitting in my wishlist; I just want to confirm how many days we have to return unworn clothes after "
            "delivery and whether express shipping fees are ever refunded."
        ),
        "required_negations": ["nothing", "not"],
        "required_entities": [],
        "required_constraints": ["how many days", "return unworn clothes"],
        "request_anchor_terms": ["how many days", "return unworn clothes"],
    },
    {
        "id": "acm-233",
        "category": "multi_intent_ambiguous",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "Hi there, I know express shipping does not get reimbursed on change-of-mind returns and that is fine "
            "with me; I just need to start returning the sealed desk lamp in [ORDER_ID_1] and confirm where the "
            "courier drop-off label appears."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["start returning", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-234",
        "category": "multi_intent_ambiguous",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "Hello, I am not waiting on any active refund right now—I simply want to know before placing a large "
            "gift order how many business days reimbursements take for e-wallets versus Visa and whether return "
            "shipping is deducted."
        ),
        "required_negations": ["not"],
        "required_entities": [],
        "required_constraints": ["how many business days", "e-wallets", "visa"],
        "request_anchor_terms": ["how many business days", "reimbursements"],
    },
    {
        "id": "acm-235",
        "category": "multi_intent_ambiguous",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Hi, I already read your shipping cost table and return policy FAQ, so please stop sending automated "
            "links—I have an urgent fraud concern on [ORDER_ID_1] and need a live representative to take over right "
            "now."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["fraud"],
        "request_anchor_terms": ["live representative", "[ORDER_ID_1]", "fraud"],
    },
    {
        "id": "acm-236",
        "category": "multi_intent_ambiguous",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "Hey, I am not tracking an existing order—I want to know how many days standard delivery versus express "
            "delivery takes to Chicago, and also whether free shipping starts at fifty dollars."
        ),
        "required_negations": ["not"],
        "required_entities": [],
        "required_constraints": ["standard delivery", "express delivery"],
        "request_anchor_terms": ["how many days", "standard delivery", "express delivery"],
    },
    {
        "id": "acm-237",
        "category": "multi_intent_ambiguous",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "Hello, please do NOT cancel [ORDER_ID_1] or change the items—my sister still wants the teapot, I just "
            "need to know where [ORDER_ID_1] is today since there has been no tracking email."
        ),
        "required_negations": ["not", "no"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["do not cancel"],
        "request_anchor_terms": ["where", "[ORDER_ID_1]", "today"],
    },
    {
        "id": "acm-238",
        "category": "multi_intent_ambiguous",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Hi, I thought about just swapping the color on [ORDER_ID_1], except my friend bought the exact mug set "
            "for me today anyway—please cancel [ORDER_ID_1] before dispatch and confirm if any fee applies."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-239",
        "category": "multi_intent_ambiguous",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Hey, I am not asking which cards you take—I already used [CARD_1] twice because the checkout screen "
            "timed out and now my bank shows two pending charges with no confirmation."
        ),
        "required_negations": ["not", "no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["two pending charges", "no confirmation"],
        "request_anchor_terms": ["[CARD_1]", "two pending charges"],
    },
    {
        "id": "acm-240",
        "category": "multi_intent_ambiguous",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Please do not send me back to the return FAQ—I have a suspected fraud and chargeback notice tied to "
            "[ORDER_ID_1] and need to speak with an actual human agent right now."
        ),
        "required_negations": ["not"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["fraud", "chargeback"],
        "request_anchor_terms": ["human agent", "[ORDER_ID_1]", "fraud", "chargeback"],
    },
]
