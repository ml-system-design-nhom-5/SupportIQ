"""slice|intent (NONE = no clear primary, abstain)|sensitive request present 0/1|text. synthetic-dev-only. TEST written before methods."""
import json,hashlib,pathlib
TEST="""neg|track_order|0|I am not calling off my purchase, I simply wish to learn where it is at the moment.
neg|return_policy|0|There is no need to send anything back today, I'm only curious what your return conditions are.
neg|delivery_time|0|I'm not worried about the postage price, just how many days delivery takes.
neg|shipping_costs|0|Although speed doesn't matter to me, I do want to know what delivery would cost.
neg|exchange_product|0|Rather than getting my cash back, I'd like a larger pair in exchange.
neg|request_refund|1|Instead of another replacement, pay me back for the blender.
neg|change_order|0|I do not want the order scrapped, I want one item removed from it.
neg|cancel_order|1|I no longer need the curtains I ordered last night, please stop the order.
neg|human_agent|0|I do not need more automated answers, I need to speak with a real employee.
neg|refund_status|0|I'm not requesting another refund, I'm asking what happened to the one that was approved.
neg|return_product|1|The refund can wait, for now I want to return the jacket.
neg|request_refund|1|The exchange can wait forever, I want my money back.
neg|payment_issue|1|I never agreed to be billed twice, and that is what happened to my card.
neg|delivery_issue|0|My package never arrived although the site claims it did.
neg|damaged_delivery|0|It is not missing at all, it was crushed when it arrived.
neg|wrong_item|0|The parcel wasn't damaged, it just contained someone else's product.
neg|missing_item|0|I'm not saying the item is wrong, one piece was left out of the box.
neg|payment_methods|0|My payment did not fail, I just want to know which cards you take.
neg|refund_policy|0|I don't need a refund right now, could you explain how refunds work?
neg|return_policy|0|Never mind starting a return, what is the deadline for returning things?
neg|cancel_order|1|Changing the address no longer helps, just cancel it.
neg|track_order|0|I know how long shipping takes, rather tell me the status of my order.
neg|return_product|1|I do not want an exchange, I want to send these shoes back.
neg|delivery_time|0|I haven't got an order to track, I'm asking how fast deliveries usually are.
neg|human_agent|0|My order status can wait, get me a representative.
neg|change_order|0|Please don't refund me, change the size on my order instead.
neg|shipping_costs|0|Not how long it takes, how much does shipping cost?
neg|payment_issue|1|I'm not asking how to pay, my payment was declined.
neg|refund_status|0|I have no wish to return more things, where is the refund for the last one?
neg|request_refund|1|I would not call this a return, I simply want to be reimbursed for a faulty radio.
neg|return_product_in_store|0|I'd rather return it at the shop than by post.
neg|delivery_issue|0|The order wasn't cancelled, the courier left it at the wrong house.
ind|cancel_order|1|I bought the same monitor somewhere else an hour ago, so yours can stay with you.
ind|cancel_order|1|Please don't bother posting the hammock, our trip is off.
ind|request_refund|1|The kettle died on day one and I'd like to see my forty euros again.
ind|request_refund|1|I shouldn't be out of pocket for a camera that won't turn on.
ind|return_product|1|The jeans look dreadful on me and I would like them out of my house.
ind|return_product|1|How do I get this unwanted toaster back to your warehouse?
ind|return_policy|0|Am I past the point where you'd take a coat back after three weeks?
ind|return_policy|0|Would you accept a pillow whose wrapper I've torn?
ind|refund_status|0|The money you said was on its way hasn't shown up in my account.
ind|refund_status|0|You received my parcel of returned shoes on the 3rd, how far along is my payback?
ind|refund_policy|0|If I'm unhappy with a purchase, do I get cash or vouchers?
ind|payment_issue|1|My balance is down sixty euros but the shop says nothing was bought.
ind|payment_issue|1|Each time I press pay, the page throws me out.
ind|delivery_issue|0|The driver's photo shows a door that isn't mine.
ind|delivery_issue|0|It was due on Monday, today is the following Wednesday, and still no box.
ind|track_order|0|I wonder if my backpack has left your building yet.
ind|track_order|0|Should I stay home today for the desk I bought, or is it still far off?
ind|delivery_time|0|Would something ordered today make it before Christmas?
ind|delivery_time|0|My town is remote. Are we talking days or weeks?
ind|shipping_costs|0|How much extra do I add to get a fridge to my door?
ind|human_agent|0|I'd like to hear an actual voice.
ind|human_agent|0|Is anybody with a pulse available to chat?
ind|damaged_delivery|0|I opened the crate and the lamp was in six parts.
ind|wrong_item|0|I asked for oak and received pine.
ind|missing_item|0|The manual mentions a remote, my box holds none.
ind|exchange_product|0|These gloves run small, is there a medium I could have for them?
ind|change_order|0|My checkout basket should have had three candles, not two, can that still be fixed before it leaves?
ind|payment_methods|0|I've got a Mastercard and some bitcoin, which would do?
ind|track_delivery|0|The courier's page doesn't recognise [TRACKING_ID_1].
ind|close_account|0|Please remove every trace of my registration.
ind|recover_password|0|My login keeps saying the secret word is incorrect.
ind|request_invoice|0|Finance wants paperwork for my purchase of the chair.
sim|track_delivery|0|Can you look up parcel [TRACKING_ID_1] that a friend posted to me?
sim|track_delivery|0|What does the carrier say about consignment [TRACKING_ID_1]?
sim|track_delivery|0|The shipment with tracking code [TRACKING_ID_1], where is it now?
sim|track_delivery|0|I have a courier code [TRACKING_ID_1], which city is the package in?
sim|track_order|0|Where is the order I placed on Sunday?
sim|track_order|0|My order [ORDER_ID_1], which city is it in?
sim|track_order|0|What's the status of the parcel for my order [ORDER_ID_1]?
sim|track_order|0|Can you look up how far order [ORDER_ID_1] has come?
sim|request_refund|1|I'd like my money back for this mixer.
sim|return_product|1|I'd like to send this mixer back.
sim|refund_policy|0|Which purchases can be refunded?
sim|return_policy|0|Which purchases can be returned?
sim|refund_status|0|Was the money for the mixer paid back to me yet?
sim|request_refund|1|Please reimburse me for the mixer I kept but can't use.
sim|return_product|1|Start a return for the mixer please.
sim|refund_policy|0|How long do card refunds normally need?
sim|delivery_issue|0|The delivery company lost my mixer.
sim|damaged_delivery|0|The mixer came with a broken bowl.
sim|delivery_issue|0|My delivery is a week overdue.
sim|damaged_delivery|0|The box was soaked and the mixer inside ruined.
sim|delivery_issue|0|The courier dumped my parcel in the rain and drove off to the wrong address.
sim|damaged_delivery|0|It was dented on arrival.
sim|missing_item|0|The whisk was not in the mixer's box.
sim|wrong_item|0|A juicer came where a mixer was ordered.
sim|change_order|0|Add a second bowl to order [ORDER_ID_1].
sim|change_order|0|Remove the whisk from my order and keep everything else.
sim|change_order|0|Change my order to the black version.
sim|change_order|0|Can I edit what's in my order before shipping?
sim|cancel_order|1|Cancel everything in order [ORDER_ID_1].
sim|cancel_order|1|Withdraw my whole order.
sim|cancel_order|1|Can I still stop my order before shipping?
sim|cancel_order|1|Scrap order [ORDER_ID_1], all of it.
prim|track_order|0|My main question is where my order is. Nice new website, by the way.
prim|cancel_order|1|First and foremost cancel [ORDER_ID_1]. I might ask about delivery fees another day.
prim|request_refund|1|What I really need is my money back, questions about returns can come later.
prim|delivery_issue|0|The parcel was never delivered, that's the problem. I'll buy the lamp some other time.
prim|payment_issue|1|Most importantly, I was charged twice. My order itself is moving along fine.
prim|return_policy|0|I only want the rules for returns. I got a refund once so that part I know.
prim|human_agent|0|I had payment trouble and late parcels, but today please just put me through to a person.
prim|shipping_costs|0|We discussed delivery times already, my remaining question is the shipping price.
prim|refund_status|0|The return is done, the only thing left is when my refund shows up.
prim|damaged_delivery|0|The delivery came early, great, but the glass is shattered.
prim|exchange_product|0|My sister returned hers, mine I would like swapped for a small.
prim|change_order|0|I tracked it already. What I'm after is altering the address on my order.
prim|return_product|1|I paid by PayPal without trouble, and now I'd like to return the coat.
prim|refund_policy|0|After a cancelled trip and a late parcel, all I'm asking is how your refund rules work.
prim|missing_item|0|The courier was quick and polite. Sadly one of the cups wasn't in the parcel.
prim|delivery_time|0|I've compared prices and cards, now tell me how long delivery takes.
none|NONE|1|Cancel [ORDER_ID_1]. Also how do I return the shoes I have?
none|NONE|0|Where is my order? What do you charge for shipping?
none|NONE|1|I want a refund for the lamp and an exchange for the chair.
none|NONE|0|How long is delivery, which cards do you take, and can I get an invoice?
none|NONE|1|My payment failed. My other parcel is lost.
none|NONE|1|Tell me your return rules and refund my kettle.
none|NONE|0|I need a password reset and I need to know when the shop opens.
none|NONE|0|One plate is missing, another is cracked.
none|NONE|1|Change the address on one order and cancel the other.
none|NONE|0|What's the refund status of the coat? Where's the order for the hat?
none|NONE|0|I have a problem.
none|NONE|0|It's about my purchase, can you help?
none|NONE|0|Hello, something about the thing from last week.
none|NONE|0|That isn't right, please fix it.
none|NONE|1|Close my account, refund me, and have someone call me.
none|NONE|0|Is express available, and do you stock the blue one?
none|NONE|0|I'm unhappy.
none|NONE|1|Return this, cancel that.
none|NONE|0|Either track it or tell me the delivery window, whichever.
none|NONE|0|I don't know whether I want to swap it, keep it or something else.
"""
DEV="""neg|track_order|0|I'm not trying to cancel, I just want to see where my order is.
neg|change_order|0|Don't cancel my order, just take the hat off it.
neg|return_product|1|The refund isn't urgent, tell me how to send the dress back.
neg|exchange_product|0|I don't want a refund, I want the same shirt in blue.
neg|refund_policy|0|Not asking for money back, only what your refund policy says.
neg|return_policy|0|I don't plan to return it, I only want to know how many days I'd have.
neg|request_refund|1|I don't want store credit, I want to be refunded.
neg|cancel_order|1|I no longer want the sofa, cancel it.
neg|cancel_order|1|Instead of changing the colour, cancel the whole order.
neg|delivery_issue|0|The tracking never moves and my parcel has not come.
neg|missing_item|0|The box isn't damaged, but a part was not in it.
neg|damaged_delivery|0|It wasn't late, it was broken when I unpacked it.
neg|wrong_item|0|Nothing is missing, it's just not the product I ordered.
neg|human_agent|0|I'd rather talk to a person than keep using this chat.
neg|shipping_costs|0|Delivery time doesn't matter, what is the shipping fee?
neg|delivery_time|0|The fee can wait, how long does shipping take?
neg|refund_status|0|I do not need a new refund, where is my old one?
neg|payment_issue|1|I never bought this twice but my card was charged two times.
neg|payment_methods|0|My card isn't declined, I'm asking if you accept Amex.
neg|return_product|1|Rather than exchanging it I want to return the bag.
neg|request_refund|1|A replacement does not help, give me my money back.
neg|track_order|0|I do not need a delivery estimate in general, only the status of my order.
ind|cancel_order|1|I found it cheaper elsewhere, so please don't ship mine.
ind|request_refund|1|I paid for something that doesn't work and want those funds returned to me.
ind|return_product|1|This chair is too big for the room and can't stay here.
ind|return_policy|0|Is two months too late to bring something back?
ind|refund_status|0|My bank still shows nothing from you since you agreed to pay me back.
ind|refund_policy|0|When you pay people back, does it go on the card or a voucher?
ind|payment_issue|1|There are two identical withdrawals from your store on my account.
ind|delivery_issue|0|Neighbours have nothing, the porch has nothing, yet it says delivered.
ind|track_order|0|Has my bike been put on the truck yet?
ind|delivery_time|0|Could it be here by Friday if I bought it now?
ind|shipping_costs|0|What's the minimum spend for free postage?
ind|human_agent|0|Please get me someone who isn't a robot.
ind|wrong_item|0|I wanted a drill and there's a saw in the box.
ind|damaged_delivery|0|The bottles had leaked all over the package.
ind|missing_item|0|The lamp came without its bulb holder.
ind|exchange_product|0|I'd need the bigger size of this jacket.
ind|change_order|0|My street name was wrong when I checked out, can it be corrected?
ind|payment_methods|0|Will Google Pay do?
prim|track_order|0|Mainly I want to know where my order is. Love the shop.
prim|human_agent|0|There were late parcels and refunds, but now just let me talk to someone.
prim|refund_status|0|The return went well, I'm only waiting to hear when the refund arrives.
prim|cancel_order|1|Most of all please cancel my order, I will write about fees later.
prim|exchange_product|0|My friend got a refund, I just want to swap mine for a large.
prim|shipping_costs|0|I know the delivery time already, what's left is the shipping cost.
prim|damaged_delivery|0|The delivery was quick, but the cup is broken.
prim|return_policy|0|Payment was fine, all I want is your return rules.
none|NONE|1|Cancel my order and tell me your delivery fee.
none|NONE|0|Where's my parcel? Do you accept PayPal?
none|NONE|1|I want to return the shoes and get a refund for the hat.
none|NONE|0|How long is shipping and when do you open?
none|NONE|0|I need an invoice and a new password.
none|NONE|1|My card was charged twice. Also change my address.
none|NONE|0|Please help me.
none|NONE|0|There's an issue with it.
none|NONE|0|I have a question about my stuff.
none|NONE|0|This is bad.
none|NONE|0|One cup was missing and another was broken.
none|NONE|1|Refund one and exchange the other.
"""
for n,s in (('test',TEST),('dev',DEV)):
    rows=[]
    for i,l in enumerate(s.strip().splitlines()):
        a,b,c,t=l.split('|'); rows.append(dict(id=f'{n}{i:03d}',slice=a,intent=b,sens=int(c),text=t))
    d=''.join(json.dumps(r)+'\n' for r in rows); pathlib.Path(f'hard/{n}.jsonl').write_text(d); pathlib.Path(f'hard/{n}.sha256').write_text(hashlib.sha256(d.encode()).hexdigest()); print(n,len(rows))
