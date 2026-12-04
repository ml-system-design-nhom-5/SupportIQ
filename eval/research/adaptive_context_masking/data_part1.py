"""First 120 independently authored customer support messages (categories 1-3).

Categories:
1. punctuated_long_intro (40 messages, >64 DistilBERT tokens)
2. unpunctuated_run_on (40 messages, mix of <=64 and >64 tokens)
3. misleading_history_short (40 messages, <=64 DistilBERT tokens)
"""

from __future__ import annotations

RECORDS_PART1: list[dict[str, object]] = [
    # =========================================================================
    # 1. punctuated_long_intro (40 messages, >64 tokens)
    # =========================================================================
    {
        "id": "acm-001",
        "category": "punctuated_long_intro",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "Hello support team, I hope your week is off to a steady start. My husband and I are renovating our "
            "downstairs pantry before our parents visit next Saturday, and we picked out four matching brass cabinet "
            "handles from your hardware section because nothing at the neighborhood store had the right spacing. "
            "The confirmation email landed right away and my bank cleared the charge on Monday morning. Since then, "
            "the account page has not updated beyond label created, so could you tell me where [ORDER_ID_1] is right now?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where", "[ORDER_ID_1]", "right now"],
    },
    {
        "id": "acm-002",
        "category": "punctuated_long_intro",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I placed a fairly large kitchenware purchase about twenty minutes ago while sitting on "
            "the commuter train, and the signal kept dropping right as I was reviewing the cart. When I finally got "
            "off at my station and checked my inbox, I realized my partner had already bought the exact same espresso "
            "grinder from a shop near his office this morning. Nothing has been packed yet as far as I can see, so "
            "please stop [ORDER_ID_1] before it goes to the warehouse."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["stop", "[ORDER_ID_1]", "warehouse"],
    },
    {
        "id": "acm-003",
        "category": "punctuated_long_intro",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "Hi there, I am helping organize a small photography workshop for twelve college students at the end of "
            "the month, and we still need to source spare memory card cases and lens cloths for everyone attending. "
            "Our department treasurer only releases funds once we confirm that supplies can reach a suburban campus "
            "before the event kicks off on the twenty-eighth. Before I submit the requisition form, how many business "
            "days does standard shipping usually take compared with express delivery?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["standard", "express"],
        "request_anchor_terms": ["how many business days", "standard shipping", "express"],
    },
    {
        "id": "acm-004",
        "category": "punctuated_long_intro",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "Hello, I live in an apartment building with a staffed front desk that signs for every parcel between eight "
            "in the morning and nine at night, and we also have security cameras facing the mailroom shelves. I waited "
            "all day yesterday because the courier link promised drop-off by six, and I even asked the concierge twice "
            "before bedtime. The tracking page now claims [ORDER_ID_1] was handed to a resident at 4:15 PM, yet nothing "
            "ever arrived at our building."
        ),
        "required_negations": ["never"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["handed to a resident", "never arrived"],
        "request_anchor_terms": ["[ORDER_ID_1]", "never arrived"],
    },
    {
        "id": "acm-005",
        "category": "punctuated_long_intro",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Good morning! My daughter is heading off to her first semester at university in September, and we have "
            "been slowly putting together a list of bedding, desk lamps, and storage bins over the past few weekends. "
            "I noticed your homepage banner advertises complimentary ground postage once a basket hits a certain total, "
            "though it did not spell out whether oversized lamps qualify for that waiver. What is the exact cart "
            "threshold for free shipping and how much do you charge under it?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["free shipping", "threshold"],
        "request_anchor_terms": ["threshold", "free shipping", "how much do you charge"],
    },
    {
        "id": "acm-006",
        "category": "punctuated_long_intro",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "Hello, I am thinking about picking up a pair of insulated hiking boots for my brother's birthday next "
            "Friday, but he has fairly wide feet and half-sizes fit him unpredictably depending on the brand. Since "
            "he will not open the box until dinner next week and might only try them on indoors on carpet, I want to "
            "be sure we do not get stuck with footwear he cannot wear. How many days after delivery can unworn shoes "
            "be sent back, and who covers the return postage?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["how many days", "return postage"],
        "request_anchor_terms": ["how many days", "sent back", "return postage"],
    },
    {
        "id": "acm-007",
        "category": "punctuated_long_intro",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "Hi team, I ordered a wool throw blanket and two linen cushion covers for our guest bedroom last week "
            "because the photos looked like a warm oatmeal shade that matched our curtains. When I held the cushions "
            "up next to the headboard in daylight this morning, the undertone turned out to be much cooler grey than "
            "expected, though the packaging and tags are still untouched. Could you start a return for the two cushion "
            "covers from [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["start a return", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-008",
        "category": "punctuated_long_intro",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "Good evening, I am reading through your help center before placing a large seasonal order for our office "
            "breakroom, since our accounting department always asks me to document payment timelines before approving "
            "corporate card purchases. Whenever an approved reimbursement is issued back to an international Visa or "
            "a digital wallet, how long does it normally take for the funds to post, and are original delivery charges "
            "ever reimbursed?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["visa", "digital wallet", "delivery charges"],
        "request_anchor_terms": ["how long", "reimbursement", "funds to post"],
    },
    {
        "id": "acm-009",
        "category": "punctuated_long_intro",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "Hello, I bought a portable blender to bring along on a two-week camping trip in the mountains, and I spent "
            "twenty minutes charging it overnight before leaving so we could make smoothies on the road. Even after "
            "switching outlets and trying a second USB-C cable, the motor refuses to spin and the indicator light just "
            "blinks red three times. Since I cannot use a dead appliance, I would like my money back for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["money back", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-010",
        "category": "punctuated_long_intro",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Hi support, thank you for helping me drop off the defective toaster at the parcel locker earlier this "
            "month. The carrier scan showed the box reaching your warehouse Dock B on the fourteenth, and an automated "
            "message told me inspection passed two days later. My banking app still shows zero incoming credits on "
            "[CARD_1] today, so has the reimbursement for [ORDER_ID_1] actually been released yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[CARD_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["reimbursement", "[ORDER_ID_1]", "released yet"],
    },
    {
        "id": "acm-011",
        "category": "punctuated_long_intro",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Hello, I tried checking out on your mobile site during my lunch break with a pair of running shorts and "
            "some hydration tablets. When I tapped submit, the spinner hung for almost forty seconds and threw a generic "
            "gateway timeout banner without generating any confirmation number. Now my bank statement lists two pending "
            "authorizations of the exact same amount on [CARD_1] and nothing shows under my orders."
        ),
        "required_negations": [],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["two pending authorizations"],
        "request_anchor_terms": ["two pending authorizations", "gateway timeout", "[CARD_1]"],
    },
    {
        "id": "acm-012",
        "category": "punctuated_long_intro",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I have spent the last twenty minutes clicking through automated help articles and trying "
            "different menu options, and none of the scripted answers fit the customs hold on my shipment. My business "
            "needs paperwork signed today before the depot releases the crate for local pickup tomorrow morning. Please "
            "put me through to a live specialist who can look at [ORDER_ID_1] with me."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["live specialist", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-013",
        "category": "punctuated_long_intro",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "Hi there, I placed a gift purchase for my aunt's retirement dinner this coming Sunday, and I picked your "
            "store specifically because the product listing said items ship out from your central depot. I noticed the "
            "weekend has come and gone and I still have not seen a dispatch notification in [EMAIL_1]. Could you look "
            "up whether [ORDER_ID_1] has left the warehouse yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "left the warehouse"],
    },
    {
        "id": "acm-014",
        "category": "punctuated_long_intro",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Hello, I just finished talking with our event planner on the phone after submitting a bulk tableware "
            "purchase ten minutes ago, and she informed me the venue is already providing linens and plates at no "
            "extra cost. I want to avoid shipping boxes back and forth unnecessarily if the warehouse team has not "
            "picked the items yet. Is it still possible to call off [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["call off", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-015",
        "category": "punctuated_long_intro",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "Good morning, I ordered a ceramic pour-over kettle well ahead of schedule because we are hosting friends "
            "from out of town this weekend. The carrier status updated to out for delivery on Tuesday morning, then "
            "switched to weather exception on Wednesday, and has remained frozen at the regional hub for four straight "
            "days. Since it is now well past the promised window, can you investigate why [ORDER_ID_1] is stuck?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["past the promised window", "stuck"],
        "request_anchor_terms": ["[ORDER_ID_1]", "stuck", "past the promised window"],
    },
    {
        "id": "acm-016",
        "category": "punctuated_long_intro",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "Hi there, I bought a standing desk converter during your spring sale because I expected to work from my "
            "spare room full time starting this Monday. My company just announced we are moving back into the downtown "
            "office four days a week, so the box is sitting unopened beside my front door. How do I submit a return "
            "request for the desk converter in [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["return request", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-017",
        "category": "punctuated_long_intro",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "Hello support, I purchased a waterproof cycling jacket last Thursday expecting bright commuter yellow as "
            "shown on the main gallery photo, because I ride home after dark along unlit bike paths. When I opened the "
            "parcel today, the fabric is a muted olive tone that barely stands out in headlights. Rather than keeping "
            "something unsafe for night riding, I want a full refund for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["full refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-018",
        "category": "punctuated_long_intro",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I spoke with one of your colleagues last Monday after cancelling an out-of-stock air "
            "purifier, and she emailed a confirmation note saying my credit would be triggered automatically within "
            "forty-eight hours. It has now been six business days and my e-wallet balance has not changed by a cent. "
            "Could you check on the progress of my refund for [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["progress of my refund"],
        "request_anchor_terms": ["progress of my refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-019",
        "category": "punctuated_long_intro",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Hi, I received a gift voucher from my coworkers for my anniversary and tried applying the code alongside "
            "my debit card to cover a new cast-iron dutch oven. Every time I hit apply, the promo box clears itself "
            "and my debit card gets declined with an authentication error even though my bank confirmed there is no "
            "hold. Why is checkout rejecting payment on my cart?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["declined"],
        "request_anchor_terms": ["rejecting payment", "declined"],
    },
    {
        "id": "acm-020",
        "category": "punctuated_long_intro",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Hello, I live on an outer island just off the mainland ferry route, and most online retailers either add "
            "surprise surcharges at the final screen or refuse heavy parcels altogether. Before I spend an hour loading "
            "my cart with garden tools and potting soil, I want to budget properly. Could you explain how delivery fees "
            "are calculated for remote postcodes?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["remote postcodes"],
        "request_anchor_terms": ["delivery fees", "calculated"],
    },
    {
        "id": "acm-021",
        "category": "punctuated_long_intro",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "Hi there, our cycling club is organizing a charity ride two weekends from now, and we want to order matching "
            "water bottles before everyone leaves town on Thursday evening. Since we have never used your expedited "
            "courier option before, I want to make sure the timing lines up with our schedule. Do you offer weekend "
            "dispatch and how fast does express delivery generally arrive?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["weekend", "express delivery"],
        "request_anchor_terms": ["weekend dispatch", "how fast", "express delivery"],
    },
    {
        "id": "acm-022",
        "category": "punctuated_long_intro",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I am buying skincare serums and a facial steamer as part of a wedding gift basket for my "
            "cousin, and I noticed some beauty categories carry special hygiene restrictions across online stores. "
            "Just in case she already owns one of these products and asks me for the gift receipt, what items are "
            "excluded from your return eligibility rules?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["excluded", "return eligibility"],
        "request_anchor_terms": ["excluded", "return eligibility"],
    },
    {
        "id": "acm-023",
        "category": "punctuated_long_intro",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "Hello, I am comparing two payment options before buying a standing mixer for my mother's bakery hobby. "
            "If we end up having to send an appliance back within the allowed window, our family prefers getting money "
            "returned to the original bank account rather than locked into store vouchers. Under what conditions do "
            "you issue cash refunds to the original card versus store credit?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["original card", "store credit"],
        "request_anchor_terms": ["conditions", "cash refunds", "store credit"],
    },
    {
        "id": "acm-024",
        "category": "punctuated_long_intro",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "Hi, I have been trying to sort out an address mismatch between our billing department and our warehouse "
            "receiving dock, and every form on the help page keeps looping me back to standard FAQ cards. Because this "
            "involves an urgent corporate invoice and delivery hold on [ORDER_ID_1], I really cannot resolve it with "
            "a bot. Can an actual representative call or chat with me right now?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["actual representative", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-025",
        "category": "punctuated_long_intro",
        "true_intent": "damaged_delivery",
        "has_misleading_history": False,
        "text": (
            "Hello, I waited carefully at home this morning for the courier carrying my dining room pendant lights "
            "because glass fixtures are fragile and I wanted to inspect the carton immediately. When the driver set "
            "the box down on the porch, one corner was completely crushed and wet from rain, and opening it revealed "
            "two shattered glass shades inside [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["crushed", "shattered"],
        "request_anchor_terms": ["crushed", "shattered", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-026",
        "category": "punctuated_long_intro",
        "true_intent": "missing_item",
        "has_misleading_history": False,
        "text": (
            "Good evening, my son and I cleared off the kitchen table tonight so we could assemble the new espresso "
            "setup and organize all the accessories I bought during your weekend promo. The packing slip inside the "
            "sealed carton lists four items, yet after emptying every piece of bubble wrap we found only three boxes "
            "and the stainless tamper is missing from [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["missing"],
        "request_anchor_terms": ["missing", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-027",
        "category": "punctuated_long_intro",
        "true_intent": "wrong_item",
        "has_misleading_history": False,
        "text": (
            "Hi team, I ordered a dark walnut monitor riser to match my desk setup because I am starting a new remote "
            "job on Monday morning and wanted my workspace ready over the weekend. The outer shipping label has my "
            "name and [ORDER_ID_1] printed correctly, but inside the box is a white plastic bathroom organizer instead "
            "of the monitor stand I ordered."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["instead of"],
        "request_anchor_terms": ["bathroom organizer instead", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-028",
        "category": "punctuated_long_intro",
        "true_intent": "change_order",
        "has_misleading_history": False,
        "text": (
            "Hello, I placed an order for bed sheets and pillowcases earlier this evening while visiting my parents, "
            "and my browser autofill quietly populated their street address instead of my own apartment across town. "
            "The confirmation shows [ORDER_ID_1] is still awaiting warehouse pick, so can you update the delivery "
            "destination to [ADDRESS_1] before dispatch?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["delivery destination"],
        "request_anchor_terms": ["update the delivery destination", "[ORDER_ID_1]", "[ADDRESS_1]"],
    },
    {
        "id": "acm-029",
        "category": "punctuated_long_intro",
        "true_intent": "exchange_product",
        "has_misleading_history": False,
        "text": (
            "Good morning, I bought a merino crewneck sweater as an anniversary surprise for my husband, and I guessed "
            "medium based on the cotton shirts he usually wears from other labels. He tried it on over a tee for ten "
            "seconds last night and the shoulders are noticeably tight. Can we swap the medium in [ORDER_ID_1] for "
            "a large instead?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["swap", "large"],
        "request_anchor_terms": ["swap", "[ORDER_ID_1]", "large"],
    },
    {
        "id": "acm-030",
        "category": "punctuated_long_intro",
        "true_intent": "return_product_in_store",
        "has_misleading_history": False,
        "text": (
            "Hi there, I bought a desk chair mat online last week because the downtown showroom did not have time to "
            "ring me up before closing, and once I unrolled it at home I realized it is too small for my corner desk. "
            "Since I already work two blocks away from your flagship branch, can I bring [ORDER_ID_1] back to the "
            "physical store counter this afternoon?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["physical store counter", "branch"],
        "request_anchor_terms": ["bring", "[ORDER_ID_1]", "physical store counter"],
    },
    {
        "id": "acm-031",
        "category": "punctuated_long_intro",
        "true_intent": "payment_methods",
        "has_misleading_history": False,
        "text": (
            "Hello, I am helping my retired father pick out an ergonomic reading lamp from your catalog because his "
            "old desk light finally gave out yesterday. He refuses to type his primary credit card number on unfamiliar "
            "websites and prefers either local e-wallets or paying through an installment plan. Which payment options "
            "do you accept at checkout?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": [],
        "request_anchor_terms": ["which payment options", "accept"],
    },
    {
        "id": "acm-032",
        "category": "punctuated_long_intro",
        "true_intent": "track_delivery",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, a friend shipped a housewarming parcel to our new apartment using your partner courier "
            "and only texted me the carrier reference number after losing the original receipt. I entered the code "
            "on the carrier's mobile site twice and got a blank screen both times. Could you check the latest transit "
            "scan for [TRACKING_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[TRACKING_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["latest transit scan", "[TRACKING_ID_1]"],
    },
    {
        "id": "acm-033",
        "category": "punctuated_long_intro",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "Hi, I ordered three hardcover cookbooks for a neighborhood book swap we are hosting next Wednesday night, "
            "and I chose your shop because the product page said all three titles were sitting in stock ready to ship. "
            "Five days have gone by without any courier SMS to [PHONE_1], so can you tell me the current status of "
            "[ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[PHONE_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["current status", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-034",
        "category": "punctuated_long_intro",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "Hello, I woke up early this morning to grab a space heater before the cold snap hit, and in my rush I "
            "accidentally clicked the 220V model meant for workshops instead of the bedroom unit I actually wanted. "
            "Because I only placed the checkout ten minutes ago, could you cancel [ORDER_ID_1] right away so I can "
            "buy the right version?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-035",
        "category": "punctuated_long_intro",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "Good evening, I took half a day off work today after getting a morning text saying the courier would drop "
            "off my standing fan between one and four. Nobody rang our intercom, no delivery slip was left in the "
            "lobby, and now the tracking log says attempted delivery failed due to closed premises for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["attempted delivery failed"],
        "request_anchor_terms": ["attempted delivery failed", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-036",
        "category": "punctuated_long_intro",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "Hi there, I bought a leather laptop sleeve to take on a week-long business conference starting tomorrow, "
            "and when I unpacked it tonight the zipper track split open on the very first pull. I do not have time "
            "to wait around for a replacement before my flight, so I need a reimbursement for [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["reimbursement", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-037",
        "category": "punctuated_long_intro",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "Hello, I appreciate your warehouse team confirming by email last Thursday that my returned air fryer had "
            "been inspected and cleared for payout. Since our household budget resets on the first of the month, I "
            "keep refreshing my banking statement and still see no deposit. Where does the refund for [ORDER_ID_1] "
            "stand today?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where does the refund", "[ORDER_ID_1]", "stand"],
    },
    {
        "id": "acm-038",
        "category": "punctuated_long_intro",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "Good morning, I noticed on my invoice summary for [ORDER_ID_1] that an unexpected handling and delivery "
            "line of twelve dollars was added right before confirmation, even though every single item in my cart "
            "came from the same domestic warehouse and totaled over seventy dollars. Why was I billed a shipping fee "
            "on [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["shipping fee"],
        "request_anchor_terms": ["why was i billed", "shipping fee", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-039",
        "category": "punctuated_long_intro",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "Hi, I am looking at buying an espresso machine that comes in a heavy double-walled display box with foam "
            "inserts, and I want to know how your return rules treat opened kitchen appliances before I commit. If we "
            "break the outer tape just to check the countertop footprint and decide against it, can we still return "
            "an opened item under your policy?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["opened item"],
        "request_anchor_terms": ["return", "opened item", "policy"],
    },
    {
        "id": "acm-040",
        "category": "punctuated_long_intro",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "Good afternoon, I tried placing a birthday order for my wife earlier using our joint bank card, and the "
            "bank's one-time SMS code screen froze right after I typed the six digits. My banking app alerts me that "
            "money left the account, yet [ORDER_ID_1] still shows unpaid in my profile. Could you fix this payment "
            "error on [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["money left", "unpaid"],
        "request_anchor_terms": ["payment error", "[ORDER_ID_1]"],
    },

    # =========================================================================
    # 2. unpunctuated_run_on (40 messages, mix of <=64 and >64 tokens)
    # =========================================================================
    {
        "id": "acm-041",
        "category": "unpunctuated_run_on",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "hey sorry to bug you i ordered some noise cancelling headphones for my flight on friday morning and my "
            "account page still just says awaiting courier pickup since tuesday night i checked spam in [EMAIL_1] too "
            "and nothing came through so can you tell me where [ORDER_ID_1] is right now before i leave for the airport"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where", "[ORDER_ID_1]", "right now"],
    },
    {
        "id": "acm-042",
        "category": "unpunctuated_run_on",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "hi i literally just hit place order two minutes ago while rushing out the door to catch a bus to the "
            "train station and my phone screen kept glitching in the rain so i didnt notice i picked the wrong "
            "voltage for the travel hair dryer my sister lives in europe and needs dual voltage so please cancel "
            "[ORDER_ID_1] right away before anybody packs it"
        ),
        "required_negations": ["didnt"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-043",
        "category": "unpunctuated_run_on",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "hey quick question im trying to get camping lanterns and spare batteries together for our scout trip "
            "up in the pines next weekend and i live about forty minutes outside the city center down a rural route "
            "where couriers sometimes skip saturdays so before i pay extra at checkout how many days does standard vs "
            "express shipping actually take to arrive"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["standard", "express"],
        "request_anchor_terms": ["how many days", "standard", "express"],
    },
    {
        "id": "acm-044",
        "category": "unpunctuated_run_on",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "hello i been waiting at home in our kitchen since noon with the front blinds open because the carrier "
            "update said [ORDER_ID_1] was out on the local van for dropoff today and now suddenly it says delivered "
            "to front porch at 3pm except i walked out front checked behind the planters and asked both neighbors "
            "and there is no parcel anywhere"
        ),
        "required_negations": ["no"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["delivered", "no parcel"],
        "request_anchor_terms": ["[ORDER_ID_1]", "no parcel"],
    },
    {
        "id": "acm-045",
        "category": "unpunctuated_run_on",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "hi i put two ceramic bowls a wooden spoon set and a small kettle in my bag tonight while browsing on my "
            "tablet and went to checkout thinking it would be free delivery over fifty bucks like the promo banner "
            "says on top of the page but theres still a nine dollar courier line showing up so why am i getting "
            "charged shipping"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["charged shipping"],
        "request_anchor_terms": ["why am i getting charged shipping"],
    },
    {
        "id": "acm-046",
        "category": "unpunctuated_run_on",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "hey i want to grab a quilted winter parka for my dad while its on markdown this week because his old "
            "coat zipper broke last month but hes super picky about collar height and wont even visit us from out of "
            "town until next sunday so how long is the return window and do we have to pay for the return label if "
            "it doesnt fit"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["return window", "return label"],
        "request_anchor_terms": ["how long", "return window", "pay for the return label"],
    },
    {
        "id": "acm-047",
        "category": "unpunctuated_run_on",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "hi there i got my box of brushed curtain rods from [ORDER_ID_1] yesterday afternoon after work and held "
            "them up over our living room window frame tonight under the lamp and the bronze finish clashes badly "
            "with our silver door handles so i havent opened the mounting bag and i need to send these back"
        ),
        "required_negations": ["havent"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["send these back", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-048",
        "category": "unpunctuated_run_on",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "hello before i order a pricey espresso machine on my personal debit card for our studio office i just "
            "wanna understand your refund rules in plain words like if something gets sent back unopened inside the "
            "box how many business days does it take to hit my bank account and do you deduct restocking fees"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["business days", "restocking fees"],
        "request_anchor_terms": ["refund rules", "how many business days"],
    },
    {
        "id": "acm-049",
        "category": "unpunctuated_run_on",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "hey i plugged in the brass desk lamp from [ORDER_ID_1] as soon as i unwrapped the bubble wrap tonight "
            "and the dimmer switch just flickers wildly and shuts off after five seconds even in another wall outlet "
            "in the hallway i dont want another faulty unit just give me my money back for [ORDER_ID_1]"
        ),
        "required_negations": ["dont"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["money back"],
        "request_anchor_terms": ["money back", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-050",
        "category": "unpunctuated_run_on",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "hi i dropped the sealed blender return off at the neighborhood locker last monday morning on my way to "
            "work and got an email wednesday afternoon saying your warehouse dock received it and approved the payout "
            "but i keep checking [CARD_1] every morning with coffee and nothing has landed yet so where is my refund "
            "for [ORDER_ID_1]"
        ),
        "required_negations": ["nothing"],
        "required_entities": ["[ORDER_ID_1]", "[CARD_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where is my refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-051",
        "category": "unpunctuated_run_on",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "yo i tried buying a waterproof backpack on safari on my phone just now while riding the ferry and when "
            "i approved the bank prompt the checkout page went blank and reloaded an empty cart then i opened my "
            "banking app and saw two identical charges taken off [CARD_1] with no order confirmation anywhere"
        ),
        "required_negations": ["no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["two identical charges", "no order confirmation"],
        "request_anchor_terms": ["two identical charges", "[CARD_1]"],
    },
    {
        "id": "acm-052",
        "category": "unpunctuated_run_on",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "look ive tried clicking every single button in this chat window for fifteen minutes while sitting on my "
            "lunch break and none of the canned links let me attach the signed customs letter for [ORDER_ID_1] i "
            "need an actual human agent to take a look with me right now please transfer me"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["human agent", "transfer me", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-053",
        "category": "unpunctuated_run_on",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "hi i ordered birthday craft gifts for my nieces party this coming saturday afternoon and picked your "
            "site because the item page promised quick dispatch from the local depot yet [ORDER_ID_1] has been stuck "
            "on preparing shipment for four whole days now any idea when it actually moves"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "when it actually moves"],
    },
    {
        "id": "acm-054",
        "category": "unpunctuated_run_on",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "sorry i totally messed up the quantity on [ORDER_ID_1] just now because my toddler tapped the plus icon "
            "while i was setting my phone down and it ordered four fleece blankets instead of one please cancel "
            "[ORDER_ID_1] immediately before it leaves"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-055",
        "category": "unpunctuated_run_on",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "hey my parcel for [ORDER_ID_1] was supposed to arrive last tuesday before our guests showed up and i "
            "gave the courier an extra couple days because of rain yet the tracker hasnt moved from the sorting "
            "center in six straight days i think its lost"
        ),
        "required_negations": ["hasnt"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["lost"],
        "request_anchor_terms": ["[ORDER_ID_1]", "hasnt moved", "lost"],
    },
    {
        "id": "acm-056",
        "category": "unpunctuated_run_on",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "hello i unpacked the stainless kettle from [ORDER_ID_1] this morning and washed it out once before "
            "making tea and it leaks hot water straight out the seam on the base every single time i boil it i took "
            "a short video and just want to claim a refund please"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["claim a refund", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-057",
        "category": "unpunctuated_run_on",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "hi you guys inspected my returned toaster and approved my reimbursement for [ORDER_ID_1] eight business "
            "days ago and even sent the confirmation email over to [EMAIL_1] last week but my online bank balance "
            "still shows nothing pending yet"
        ),
        "required_negations": ["nothing"],
        "required_entities": ["[ORDER_ID_1]", "[EMAIL_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["reimbursement", "[ORDER_ID_1]", "nothing pending"],
    },
    {
        "id": "acm-058",
        "category": "unpunctuated_run_on",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "hi i been trying to check out for ten minutes on chrome and firefox and i keep entering my [CARD_1] "
            "details carefully and clicking pay now and the screen freezes for twenty seconds then tells me payment "
            "failed even though my card works everywhere else"
        ),
        "required_negations": [],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["payment failed"],
        "request_anchor_terms": ["payment failed", "[CARD_1]"],
    },
    {
        "id": "acm-059",
        "category": "unpunctuated_run_on",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "hello i bought two woven table runners in [ORDER_ID_1] for thanksgiving dinner at our house next week "
            "and laid one carefully over the cloth tonight and they turned out way too narrow for our dining table "
            "i kept the seals intact how do i start returning them"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["start returning", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-060",
        "category": "unpunctuated_run_on",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "please stop giving me automated faq cards i have a weird billing mismatch on [ORDER_ID_1] and just need "
            "a real person to look at my account"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["real person", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-061",
        "category": "unpunctuated_run_on",
        "true_intent": "change_order",
        "has_misleading_history": False,
        "text": (
            "hey i just ordered sneakers under [ORDER_ID_1] five minutes ago and realized my old apartment is still "
            "saved on my profile i moved last week so can you switch the shipping address to [ADDRESS_1] before it "
            "gets picked up by the carrier"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["shipping address"],
        "request_anchor_terms": ["switch the shipping address", "[ORDER_ID_1]", "[ADDRESS_1]"],
    },
    {
        "id": "acm-062",
        "category": "unpunctuated_run_on",
        "true_intent": "damaged_delivery",
        "has_misleading_history": False,
        "text": (
            "hi i opened the parcel for [ORDER_ID_1] on my kitchen counter just now and the cardboard corner was "
            "dented hard and both stoneware pasta bowls inside arrived cracked down the middle"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["cracked"],
        "request_anchor_terms": ["cracked", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-063",
        "category": "unpunctuated_run_on",
        "true_intent": "missing_item",
        "has_misleading_history": False,
        "text": (
            "hello i unpacked [ORDER_ID_1] right after the courier left and the slip says there should be three "
            "stainless mixing bowls and a lid set inside the carton but the silicone lids were completely left out"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["left out"],
        "request_anchor_terms": ["left out", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-064",
        "category": "unpunctuated_run_on",
        "true_intent": "wrong_item",
        "has_misleading_history": False,
        "text": (
            "hi i ordered a grey mechanical keyboard in [ORDER_ID_1] for work on monday and when i tore open the "
            "mailer bag there was a pink travel makeup mirror inside instead of what i bought"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["instead of"],
        "request_anchor_terms": ["instead of", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-065",
        "category": "unpunctuated_run_on",
        "true_intent": "exchange_product",
        "has_misleading_history": False,
        "text": (
            "hey my running jacket from [ORDER_ID_1] just got dropped off and the sleeves run way too short when i "
            "stretch my arms forward tags are still attached can i swap this medium for a large size"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["swap", "large"],
        "request_anchor_terms": ["swap", "large", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-066",
        "category": "unpunctuated_run_on",
        "true_intent": "return_product_in_store",
        "has_misleading_history": False,
        "text": (
            "hi i ordered a floor lamp online under [ORDER_ID_1] and the shade looks way bigger in my studio than i "
            "measured so instead of boxing it up for a courier can i drop it off at your downtown retail store today"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["retail store"],
        "request_anchor_terms": ["drop it off", "retail store", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-067",
        "category": "unpunctuated_run_on",
        "true_intent": "payment_methods",
        "has_misleading_history": False,
        "text": (
            "hey i left my physical wallet at the office and only have digital wallets on my phone right now do you "
            "guys take apple pay or bank transfer at checkout or only credit cards"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": [],
        "request_anchor_terms": ["take apple pay", "credit cards"],
    },
    {
        "id": "acm-068",
        "category": "unpunctuated_run_on",
        "true_intent": "track_delivery",
        "has_misleading_history": False,
        "text": (
            "hi my aunt sent me a gift parcel using your carrier and only forwarded the tracking code [TRACKING_ID_1] "
            "without any order number and the carrier site keeps timing out so can you check where [TRACKING_ID_1] is"
        ),
        "required_negations": [],
        "required_entities": ["[TRACKING_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where", "[TRACKING_ID_1]"],
    },
    {
        "id": "acm-069",
        "category": "unpunctuated_run_on",
        "true_intent": "shipping_costs",
        "has_misleading_history": False,
        "text": (
            "hello im building a cart for school supplies for my two kids and i keep seeing different shipping numbers "
            "when i add notebooks versus backpacks so how do you figure out delivery fees on mixed baskets and when is "
            "it free"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["delivery fees", "free"],
        "request_anchor_terms": ["delivery fees", "free"],
    },
    {
        "id": "acm-070",
        "category": "unpunctuated_run_on",
        "true_intent": "delivery_time",
        "has_misleading_history": False,
        "text": (
            "hi we are flying out next thursday morning and i want to grab packing cubes and a luggage scale tonight so "
            "if i place it before five pm today how many business days does express take versus regular ground post"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["express", "regular ground"],
        "request_anchor_terms": ["how many business days", "express", "regular ground"],
    },
    {
        "id": "acm-071",
        "category": "unpunctuated_run_on",
        "true_intent": "return_policy",
        "has_misleading_history": False,
        "text": (
            "hey quick policy check before i order bedding for our guest room if we wash the pillowcases or open the "
            "zippered bag does that void our ability to return them within thirty days"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["thirty days", "return"],
        "request_anchor_terms": ["policy check", "return", "thirty days"],
    },
    {
        "id": "acm-072",
        "category": "unpunctuated_run_on",
        "true_intent": "refund_policy",
        "has_misleading_history": False,
        "text": (
            "hello just wondering how refunds work on gift cards combined with credit cards like if we return half an "
            "order does the money go back onto my bank card first and how many days does that normally take"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["bank card", "how many days"],
        "request_anchor_terms": ["how refunds work", "how many days"],
    },
    {
        "id": "acm-073",
        "category": "unpunctuated_run_on",
        "true_intent": "track_order",
        "has_misleading_history": False,
        "text": (
            "hey i ordered coffee beans and filters in [ORDER_ID_1] five days ago for our weekend brunch and my "
            "account still says packing in progress without any courier handoff yet when is [ORDER_ID_1] expected to "
            "arrive"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["when is", "[ORDER_ID_1]", "expected to arrive"],
    },
    {
        "id": "acm-074",
        "category": "unpunctuated_run_on",
        "true_intent": "cancel_order",
        "has_misleading_history": False,
        "text": (
            "hi i placed [ORDER_ID_1] while sitting in traffic earlier and my partner just texted saying she already "
            "picked up the same baby monitor locally so please stop [ORDER_ID_1] before the warehouse ships it out"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["stop", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-075",
        "category": "unpunctuated_run_on",
        "true_intent": "delivery_issue",
        "has_misleading_history": False,
        "text": (
            "hello the driver marked [ORDER_ID_1] as handed to receptionist at 2pm today except i work from home in a "
            "single family house with no receptionist and my doorbell camera shows nobody walked up our driveway all "
            "afternoon"
        ),
        "required_negations": ["no", "nobody"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["marked", "nobody walked up"],
        "request_anchor_terms": ["[ORDER_ID_1]", "nobody walked up"],
    },
    {
        "id": "acm-076",
        "category": "unpunctuated_run_on",
        "true_intent": "request_refund",
        "has_misleading_history": False,
        "text": (
            "hi i waited two extra weeks past the birthday party for [ORDER_ID_1] and the parcel still hasnt shown up "
            "i had to buy a gift locally yesterday so i dont want the late parcel anymore please reimburse me for "
            "[ORDER_ID_1]"
        ),
        "required_negations": ["dont", "hasnt"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["reimburse me", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-077",
        "category": "unpunctuated_run_on",
        "true_intent": "refund_status",
        "has_misleading_history": False,
        "text": (
            "hey i cancelled my duplicate jacket order last friday and got a text saying my payout was queued yet my "
            "e-wallet is still sitting at the exact same balance on wednesday night can you tell me if the refund for "
            "[ORDER_ID_1] went through yet"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["refund for", "[ORDER_ID_1]", "went through"],
    },
    {
        "id": "acm-078",
        "category": "unpunctuated_run_on",
        "true_intent": "payment_issue",
        "has_misleading_history": False,
        "text": (
            "hi i tried paying for my cart with an e-wallet QR code and the app confirmed money left my account right "
            "as your checkout tab timed out now [ORDER_ID_1] still shows awaiting payment and tells me to pay again"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["money left", "awaiting payment"],
        "request_anchor_terms": ["timed out", "awaiting payment", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-079",
        "category": "unpunctuated_run_on",
        "true_intent": "return_product",
        "has_misleading_history": False,
        "text": (
            "hey my mom decided she wants a lighter vacuum instead of the upright model we got in [ORDER_ID_1] the box "
            "is still taped shut in our hallway so how do we generate a return label for [ORDER_ID_1]"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["return label", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-080",
        "category": "unpunctuated_run_on",
        "true_intent": "human_agent",
        "has_misleading_history": False,
        "text": (
            "hi i have an urgent delivery address lock and customs receipt issue on [ORDER_ID_1] that the automated "
            "menu keeps misunderstanding can you connect me to a live representative right now"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["live representative", "[ORDER_ID_1]"],
    },

    # =========================================================================
    # 3. misleading_history_short (40 messages, <=64 DistilBERT tokens)
    # =========================================================================
    {
        "id": "acm-081",
        "category": "misleading_history_short",
        "true_intent": "track_order",
        "has_misleading_history": True,
        "text": (
            "I already received my refund for last month's broken mug; right now I just want to check where "
            "[ORDER_ID_1] is in transit."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["where", "[ORDER_ID_1]", "transit"],
    },
    {
        "id": "acm-082",
        "category": "misleading_history_short",
        "true_intent": "shipping_costs",
        "has_misleading_history": True,
        "text": (
            "Last week my coworker cancelled her coat order and got reimbursed quickly, anyway why was a delivery fee "
            "added to [ORDER_ID_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["delivery fee"],
        "request_anchor_terms": ["why was a delivery fee added", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-083",
        "category": "misleading_history_short",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "The parcel from my previous order arrived late and damaged, though that's settled now. Today please stop "
            "[ORDER_ID_1] before dispatch."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["stop", "[ORDER_ID_1]", "before dispatch"],
    },
    {
        "id": "acm-084",
        "category": "misleading_history_short",
        "true_intent": "delivery_time",
        "has_misleading_history": True,
        "text": (
            "Even though I had to return boots last winter and wait for a refund, how many days does express shipping "
            "normally take?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["express shipping"],
        "request_anchor_terms": ["how many days", "express shipping"],
    },
    {
        "id": "acm-085",
        "category": "misleading_history_short",
        "true_intent": "delivery_issue",
        "has_misleading_history": True,
        "text": (
            "My earlier refund posted fine, thanks, but now [ORDER_ID_1] shows delivered on the app even though no "
            "parcel arrived at [ADDRESS_1]."
        ),
        "required_negations": ["no"],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["delivered", "no parcel"],
        "request_anchor_terms": ["[ORDER_ID_1]", "no parcel arrived"],
    },
    {
        "id": "acm-086",
        "category": "misleading_history_short",
        "true_intent": "return_policy",
        "has_misleading_history": True,
        "text": (
            "Once my friend got charged twice at checkout, anyway before I buy gifts today how many days do we get to "
            "send back unworn shirts?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["how many days", "unworn"],
        "request_anchor_terms": ["how many days", "send back"],
    },
    {
        "id": "acm-087",
        "category": "misleading_history_short",
        "true_intent": "return_product",
        "has_misleading_history": True,
        "text": (
            "Last time I cancelled an order before it shipped without trouble; this time I already received [ORDER_ID_1] "
            "and need to send it back."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "send it back"],
    },
    {
        "id": "acm-088",
        "category": "misleading_history_short",
        "true_intent": "refund_policy",
        "has_misleading_history": True,
        "text": (
            "My sister tracked her missing parcel yesterday, by the way how many business days do Visa refunds usually "
            "take after approval?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["visa", "business days"],
        "request_anchor_terms": ["how many business days", "visa refunds"],
    },
    {
        "id": "acm-089",
        "category": "misleading_history_short",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "I previously changed a shipping address with you guys, anyway [ORDER_ID_1] arrived dead out of the box "
            "and I want my money back."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "money back"],
    },
    {
        "id": "acm-090",
        "category": "misleading_history_short",
        "true_intent": "refund_status",
        "has_misleading_history": True,
        "text": (
            "Last month my card declined at checkout before it worked; right now I am waiting on the approved refund "
            "for [ORDER_ID_1]—has it been sent?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["approved refund", "[ORDER_ID_1]", "sent"],
    },
    {
        "id": "acm-091",
        "category": "misleading_history_short",
        "true_intent": "payment_issue",
        "has_misleading_history": True,
        "text": (
            "Yesterday I returned a sweater at your store with zero fuss, but today [CARD_1] got debited twice for "
            "one cart and shows no order."
        ),
        "required_negations": ["no"],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["debited twice", "no order"],
        "request_anchor_terms": ["[CARD_1]", "debited twice"],
    },
    {
        "id": "acm-092",
        "category": "misleading_history_short",
        "true_intent": "human_agent",
        "has_misleading_history": True,
        "text": (
            "I checked shipping costs and return windows earlier, now please connect me with a live representative "
            "about [ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["live representative", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-093",
        "category": "misleading_history_short",
        "true_intent": "track_order",
        "has_misleading_history": True,
        "text": (
            "Back in May I had to dispute a double charge, though that closed fine; could you check whether [ORDER_ID_1] "
            "has shipped yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "shipped yet"],
    },
    {
        "id": "acm-094",
        "category": "misleading_history_short",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "Last week my neighbor got a damaged box and asked for a refund, anyway I need to cancel [ORDER_ID_1] "
            "right now."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["cancel", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-095",
        "category": "misleading_history_short",
        "true_intent": "delivery_issue",
        "has_misleading_history": True,
        "text": (
            "I already cancelled my duplicate cart earlier, so ignore that; the real issue is [ORDER_ID_1] has been "
            "stuck at the hub for a week."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["stuck"],
        "request_anchor_terms": ["[ORDER_ID_1]", "stuck"],
    },
    {
        "id": "acm-096",
        "category": "misleading_history_short",
        "true_intent": "shipping_costs",
        "has_misleading_history": True,
        "text": (
            "Before you fixed my late delivery fast, thanks, now I just want to know how much standard postage costs "
            "below fifty dollars."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["standard postage costs"],
        "request_anchor_terms": ["how much", "standard postage costs"],
    },
    {
        "id": "acm-097",
        "category": "misleading_history_short",
        "true_intent": "return_policy",
        "has_misleading_history": True,
        "text": (
            "I paid with an e-wallet last month and my refund came quickly; today I only need to know if opened "
            "earbuds are returnable."
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["opened earbuds", "returnable"],
        "request_anchor_terms": ["opened earbuds", "returnable"],
    },
    {
        "id": "acm-098",
        "category": "misleading_history_short",
        "true_intent": "return_product",
        "has_misleading_history": True,
        "text": (
            "My card failed twice on Friday before going through, anyway the coat in [ORDER_ID_1] runs small and I "
            "want to return it."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "return it"],
    },
    {
        "id": "acm-099",
        "category": "misleading_history_short",
        "true_intent": "refund_policy",
        "has_misleading_history": True,
        "text": (
            "Earlier I updated my delivery address without trouble; can you tell me whether original shipping fees are "
            "refunded on returns?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": ["shipping fees", "refunded"],
        "request_anchor_terms": ["shipping fees", "refunded on returns"],
    },
    {
        "id": "acm-100",
        "category": "misleading_history_short",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "I asked about shipping speed yesterday, never mind that now—[ORDER_ID_1] never showed up and I want a "
            "reimbursement."
        ),
        "required_negations": ["never"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "reimbursement"],
    },
    {
        "id": "acm-101",
        "category": "misleading_history_short",
        "true_intent": "refund_status",
        "has_misleading_history": True,
        "text": (
            "Last month a courier left my parcel at the wrong house, unrelated though—did the approved refund for "
            "[ORDER_ID_1] post to [CARD_1] yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[CARD_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["approved refund", "[ORDER_ID_1]", "post"],
    },
    {
        "id": "acm-102",
        "category": "misleading_history_short",
        "true_intent": "payment_issue",
        "has_misleading_history": True,
        "text": (
            "Earlier I tracked [ORDER_ID_1] fine, now I am trying to pay for a new cart and [CARD_1] keeps failing "
            "at checkout."
        ),
        "required_negations": [],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["failing at checkout"],
        "request_anchor_terms": ["[CARD_1]", "failing at checkout"],
    },
    {
        "id": "acm-103",
        "category": "misleading_history_short",
        "true_intent": "human_agent",
        "has_misleading_history": True,
        "text": (
            "Last week I cancelled an order and got my refund, right now I need to speak with an actual human about "
            "[ORDER_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["actual human", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-104",
        "category": "misleading_history_short",
        "true_intent": "change_order",
        "has_misleading_history": True,
        "text": (
            "Once I had to request a refund on a broken lamp, anyway today I only need to change the delivery address "
            "on [ORDER_ID_1] to [ADDRESS_1]."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]", "[ADDRESS_1]"],
        "required_constraints": ["delivery address"],
        "request_anchor_terms": ["change the delivery address", "[ORDER_ID_1]", "[ADDRESS_1]"],
    },
    {
        "id": "acm-105",
        "category": "misleading_history_short",
        "true_intent": "damaged_delivery",
        "has_misleading_history": True,
        "text": (
            "Last time a courier delayed my parcel, nothing like that here—the box for [ORDER_ID_1] came crushed and "
            "the mug inside is shattered."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["crushed", "shattered"],
        "request_anchor_terms": ["[ORDER_ID_1]", "crushed", "shattered"],
    },
    {
        "id": "acm-106",
        "category": "misleading_history_short",
        "true_intent": "missing_item",
        "has_misleading_history": True,
        "text": (
            "I previously asked about return shipping fees, unrelated—one of the two pans is missing from [ORDER_ID_1] "
            "even though the slip lists both."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["missing"],
        "request_anchor_terms": ["missing", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-107",
        "category": "misleading_history_short",
        "true_intent": "wrong_item",
        "has_misleading_history": True,
        "text": (
            "Earlier my payment was declined before going through, anyway [ORDER_ID_1] arrived with a kettle inside "
            "instead of the toaster I ordered."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["instead of"],
        "request_anchor_terms": ["[ORDER_ID_1]", "instead of"],
    },
    {
        "id": "acm-108",
        "category": "misleading_history_short",
        "true_intent": "exchange_product",
        "has_misleading_history": True,
        "text": (
            "Last month I cancelled a jacket order, no issue there; this time I got [ORDER_ID_1] and want to swap it "
            "for size large."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["swap", "size large"],
        "request_anchor_terms": ["[ORDER_ID_1]", "swap", "size large"],
    },
    {
        "id": "acm-109",
        "category": "misleading_history_short",
        "true_intent": "return_product_in_store",
        "has_misleading_history": True,
        "text": (
            "Normally I mail returns back online, but for [ORDER_ID_1] can I drop the unopened boots off at your "
            "downtown store counter today?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["downtown store counter"],
        "request_anchor_terms": ["[ORDER_ID_1]", "downtown store counter"],
    },
    {
        "id": "acm-110",
        "category": "misleading_history_short",
        "true_intent": "payment_methods",
        "has_misleading_history": True,
        "text": (
            "Last week my Visa failed twice on another site, so before I shop here what payment methods and digital "
            "wallets do you accept?"
        ),
        "required_negations": [],
        "required_entities": [],
        "required_constraints": [],
        "request_anchor_terms": ["what payment methods", "accept"],
    },
    {
        "id": "acm-111",
        "category": "misleading_history_short",
        "true_intent": "track_delivery",
        "has_misleading_history": True,
        "text": (
            "My brother already got his refund yesterday, meanwhile I just want to check the carrier scan on "
            "[TRACKING_ID_1]."
        ),
        "required_negations": [],
        "required_entities": ["[TRACKING_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["carrier scan", "[TRACKING_ID_1]"],
    },
    {
        "id": "acm-112",
        "category": "misleading_history_short",
        "true_intent": "delivery_time",
        "has_misleading_history": True,
        "text": (
            "Last time my parcel was lost in transit, totally separate—how many days does standard delivery normally "
            "take to [ADDRESS_1]?"
        ),
        "required_negations": [],
        "required_entities": ["[ADDRESS_1]"],
        "required_constraints": ["standard delivery"],
        "request_anchor_terms": ["how many days", "standard delivery"],
    },
    {
        "id": "acm-113",
        "category": "misleading_history_short",
        "true_intent": "track_order",
        "has_misleading_history": True,
        "text": (
            "Earlier I thought about cancelling [ORDER_ID_1], never mind that, can you tell me its current shipping "
            "status?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "current shipping status"],
    },
    {
        "id": "acm-114",
        "category": "misleading_history_short",
        "true_intent": "cancel_order",
        "has_misleading_history": True,
        "text": (
            "My friend got charged twice on her card last month, anyway I need to call off [ORDER_ID_1] before the "
            "warehouse packs it."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["call off", "[ORDER_ID_1]"],
    },
    {
        "id": "acm-115",
        "category": "misleading_history_short",
        "true_intent": "delivery_issue",
        "has_misleading_history": True,
        "text": (
            "I already read your return rules, thanks, my problem now is [ORDER_ID_1] shows delivered yesterday yet "
            "nothing arrived here."
        ),
        "required_negations": ["nothing"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": ["delivered", "nothing arrived"],
        "request_anchor_terms": ["[ORDER_ID_1]", "nothing arrived"],
    },
    {
        "id": "acm-116",
        "category": "misleading_history_short",
        "true_intent": "request_refund",
        "has_misleading_history": True,
        "text": (
            "Last month I swapped a shirt size easily, not this time—the blender in [ORDER_ID_1] won't turn on and I "
            "want a refund."
        ),
        "required_negations": ["won't"],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "want a refund"],
    },
    {
        "id": "acm-117",
        "category": "misleading_history_short",
        "true_intent": "refund_status",
        "has_misleading_history": True,
        "text": (
            "Before I had a missing item from a parcel, settled now—has my approved reimbursement for [ORDER_ID_1] "
            "been issued yet?"
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["approved reimbursement", "[ORDER_ID_1]", "issued yet"],
    },
    {
        "id": "acm-118",
        "category": "misleading_history_short",
        "true_intent": "payment_issue",
        "has_misleading_history": True,
        "text": (
            "Last week my parcel arrived a day late, unrelated; today checkout took money off [CARD_1] twice for the "
            "same bag."
        ),
        "required_negations": [],
        "required_entities": ["[CARD_1]"],
        "required_constraints": ["twice"],
        "request_anchor_terms": ["[CARD_1]", "twice"],
    },
    {
        "id": "acm-119",
        "category": "misleading_history_short",
        "true_intent": "return_product",
        "has_misleading_history": True,
        "text": (
            "I paid with Apple Pay last time and got fast delivery, anyway the lamp from [ORDER_ID_1] doesn't fit my "
            "desk and I want to return it."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["[ORDER_ID_1]", "return it"],
    },
    {
        "id": "acm-120",
        "category": "misleading_history_short",
        "true_intent": "human_agent",
        "has_misleading_history": True,
        "text": (
            "I used to track parcels through the app without help, now I need a real person to review [ORDER_ID_1] "
            "for me."
        ),
        "required_negations": [],
        "required_entities": ["[ORDER_ID_1]"],
        "required_constraints": [],
        "request_anchor_terms": ["real person", "[ORDER_ID_1]"],
    },
]
