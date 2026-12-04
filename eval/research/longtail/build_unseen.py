"""Unseen set, written before any method was built. synthetic-dev-only. Frozen by sha256."""
import json,hashlib,pathlib
# intent | request | context part 1 | context part 2 (contexts hold no open request)
LONG="""cancel_order|I've changed my mind about the bookshelf, so don't send it out.|We moved into the new flat on Saturday and the lift was broken, so three friends carried everything up six floors and I still can't feel my arms.|My sister had a sofa delivered here in spring and that went fine, the drivers were polite and even took the cardboard away with them.
cancel_order|Is it too late to call off [ORDER_ID_1]?|I have been shopping with you since my daughter was born and she is starting secondary school now, which makes me feel terribly old some mornings.|A return I made in March was handled quickly, the refund arrived and I told everybody at work how easy the whole thing had been.
delivery_issue|The courier says it was handed to me, yet nothing is at my door.|Our building has twelve flats, a tiny lobby and a caretaker who only works mornings, and he has checked the cupboard twice for me already.|Earlier this year I asked you about an invoice and you answered within the hour, which is why I keep coming back to this shop.
delivery_issue|My parcel has sat in the same depot for nine days with no movement.|I teach at a primary school and the children are putting on a play next month, with costumes that the parents and I have been sewing since August.|Last time I bought fabric here I paid with a gift card, that worked perfectly, and the colours were exactly like the photographs on the page.
delivery_time|Roughly how many days does standard shipping take to a village address?|My grandmother lives in the mountains and only gets mail when the road is clear, and she has just turned ninety so we are all planning a small party.|I cancelled a duplicate order a while ago and that is all settled, the money came back and I have no complaints about it whatsoever.
delivery_time|Do you bring things on weekends as well, or only on working days?|I work night shifts at the hospital, sleep until noon and almost never hear the bell, so the neighbours have got used to signing for my things.|In June a lamp arrived cracked, you replaced it without any fuss, and the replacement is still shining on my desk as I type these words.
shipping_costs|What would I pay to have a 20 kg box sent to me?|We run a small pottery studio with two kilns, and clay is so heavy that nobody in the team wants to pick it up from town any more.|My business partner returned a wheel in autumn, that was all sorted out, and we have since bought two more of them from another seller.
shipping_costs|Why was five euros added for postage at checkout?|I was putting together a birthday present for my nephew, who collects model trains and can name every locomotive built since nineteen fifty.|The previous present was lost by the courier, you found it after a week, and he still plays with it every single day after school.
return_policy|How long do I have before an unopened kettle can no longer be sent back?|My mother already owns three kettles, which I learned at dinner, when she lined them all up on the counter and laughed until she cried.|I tracked a parcel with you in January and the map was very good, so technology is clearly something that your team takes seriously.
return_policy|Are swimsuits without the hygiene strip something you accept back?|We came home from the coast yesterday, sunburnt and happy, with sand in every shoe and about two thousand photographs to sort through together.|My card was declined once last summer, the bank fixed it the same afternoon, and I have not had any trouble paying since that day.
return_product|These boots pinch, I'd like to send them back to you.|I walk the dog twice a day through muddy fields, and he is a very large dog who believes that every puddle was put there for him.|In winter I asked a question about delivery times and got a clear answer, so thank you again to whoever was working on that evening.
return_product|What are the steps for giving the blender back to you?|Our kitchen is the size of a wardrobe, and since the new oven came we have had to keep plates in the hallway next to the coats.|My cousin had an order cancelled by mistake in May, but that was resolved long ago, and she did not mind at all in the end.
refund_policy|When a card purchase is refunded, how many business days does it usually take?|I keep a spreadsheet of the household budget, colour coded by month, and my partner says that it is the least romantic document ever made.|A jacket I ordered came in the wrong size once, you sent the right one, and I have worn it on every mountain trip since then.
refund_policy|Would a gift card purchase be paid back as store credit or as cash?|For my colleague's farewell we collected money from the entire floor, and everybody argued for a week about what kind of present was suitable.|We once waited a month for a delivery, the weather was to blame, it did arrive, and that story is told at each office party.
request_refund|I was promised a working heater and got junk, so I want my money back.|It has been below zero here all week, the pipes are making odd sounds, and the cat has moved into the laundry basket for good.|I changed my email address with you in October, which took a minute, and all the newsletters have been reaching the right inbox ever since.
request_refund|Kindly reimburse me for the tickets that I never used.|The whole family came down with flu on the same morning, so instead of going to the concert we spent the day in bed with soup.|My parcel in September came a day early, the driver was charming, and he told my son a joke about a penguin that he still repeats.
refund_status|It's been two weeks since you approved it and my bank shows no credit.|Between rent, the dentist and a new set of tyres this has been an expensive month, and the car still makes a noise when turning left.|The shop in the mall was lovely when I visited, they offered me a coffee, and the new shelves make it easier to find small things.
refund_status|Has the money for my returned coat been released yet?|Spring came early this year and there is blossom on all the trees in our street, so nobody needs thick clothes any more around here.|I paid by bank transfer the time before, that was smooth, and I think it might be my favourite way of paying for something large.
payment_issue|My bank took the amount two times for one basket.|I only log on after the twins are asleep, which on a good night is nine and on a bad night is closer to eleven thirty.|Years ago I returned a pram in one of your stores, a kind lady helped me fold it, and I still think about her sometimes.
payment_issue|Checkout keeps rejecting my Visa although there is plenty on it.|I have been planning the garden all winter, with drawings on squared paper, and the seedlings on the windowsill are already taller than my hand.|A pot arrived broken last year, you were very understanding about it, and the new one has survived frost, hail and two small children.
human_agent|Could somebody alive phone me, please?|I am seventy eight and my grandson set up this computer, he is a patient boy, but the letters are small and the buttons keep moving.|The teapot I ordered at Easter came quickly, the box was sturdy, and my friends at the club have all asked me where it is from.
human_agent|I'd rather discuss this with one of your staff than type to a machine.|It is a long tale that started when we bought the house, with its green door and the old apple tree that leans over the fence.|You refunded some paint for us in April, that was quick, and the hallway ended up yellow instead of grey, which everybody seems to prefer.
track_order|Any news on where [ORDER_ID_1] has got to?|I booked two days off to build the shed with my father in law, who has brought his own tools and a very large bag of sandwiches.|I returned a drill in summer, the process was simple, and the one I bought afterwards has been excellent for hanging up all the pictures.
track_order|Has my tent been packed and shipped yet?|We leave for the lakes on Friday, four adults and five children in two cars, and nobody has slept properly since the packing list was made.|Last season a refund took a while, it came in the end, and we spent it on ice cream in a village whose name I forget.
change_order|Please make it two lamps rather than one on the order I just placed.|We repainted the bedroom a warm white and suddenly everything looks bigger, even the wardrobe which used to swallow half of the afternoon light.|I asked about refunds before Christmas and your reply was friendly, though by then I had decided to keep the rug and it looks great.
change_order|The purchase I made this morning needs the blue cover swapped in before it ships.|My son is very particular about colours, he is four, and the red one would lead to the kind of scene that neighbours remember for years.|A delivery was late in February because of snow, it was nobody's fault, and we made the biggest snowman the street has ever seen.
damaged_delivery|The vase reached me in pieces.|My parents have their golden wedding on Sunday and forty people are coming, some from as far away as Canada, so the house is upside down.|I had a payment question in the past, it was cleared up in minutes, and I remember that the person I spoke to had a lovely voice.
damaged_delivery|When I opened the package the screen was cracked and the casing dented.|I had been saving since last winter for this, skipping takeaway coffee and cycling to work, even in the rain, and I was so excited all week.|My earlier order was cancelled when you ran out of stock, I understood completely, and I picked out a different model that same evening.
exchange_product|Could I swap these trousers for a size up?|I started baking bread in the autumn, sourdough mostly, with a starter called Boris, and it has to be said that I eat most of it myself.|A shirt I ordered from you in May came with free shipping, which was a pleasant surprise, and I have worn it at two weddings already.
exchange_product|I want to trade the green rug for the same one in grey.|The room faces north, so colours look different there from how they look anywhere else, and my flatmate insists that everything in it resembles soup.|I cancelled a curtain order in March with no trouble at all, then found a better pair in the sale, so it worked out in the end.
missing_item|The box came but the charger wasn't inside.|I use the camera for bird watching, we have kingfishers on the canal behind the house, and this is the only month when the young ones appear.|You gave me my money back for a lens in spring, all very smooth, and I spent it on a tripod that has followed me everywhere.
missing_item|Only four of the six plates I bought were in there.|We are hosting dinner for the first time since the baby was born, with a proper tablecloth and candles, and I have been cooking since Wednesday.|My neighbour had tracking trouble with another shop last week, nothing to do with you, and we laughed about it over the garden fence for ages.
wrong_item|I ordered a toaster and you sent me a hair dryer.|Mornings in our house are chaos, with three teenagers, one bathroom and a dog who waits under the table in the hope that somebody drops something.|I had a question on payment methods at New Year, you answered it well, and I have used the same wallet app ever since with no problem.
payment_methods|Is PayPal something I can use in your shop?|I have just opened a little account for hobby money, so that the knitting does not get mixed up with groceries, petrol and the electricity bill.|The wool I returned in January was refunded at once, so full marks there, and the cardigan I made with the other colour fits my brother well.
return_product_in_store|Can I hand this jumper back at your branch on Mill Street?|I pass through town on Tuesdays because of choir practice, we are singing Fauré this term, and the tenors are late as they always are.|My last parcel was left with the florist, which was actually nice, since I came home with the parcel and with a bunch of yellow tulips.
track_delivery|The courier site shows nothing for [TRACKING_ID_1], where is that package?|My aunt posts homemade jam every autumn, wrapped in at least five newspapers, and the whole family bets on how many of the jars will survive.|I closed an old account somewhere else last year, it took forever, and I promised myself never to collect so many passwords again in my life.
"""
SHORT="""indirect|cancel_order|Turns out my husband bought the same grill yesterday, so we really have no use for a second one that hasn't left your warehouse.
indirect|delivery_issue|Tracking says 'delivered' but my porch is as empty as it was this morning.
indirect|payment_issue|My statement shows your shop's name on two lines with the same amount and the same minute.
indirect|request_refund|I paid ninety dollars for a fan that doesn't spin and I expect those ninety dollars in my account.
indirect|refund_status|You confirmed weeks ago you'd pay me back, and I'm still looking at the same balance.
indirect|human_agent|I've gone round in circles with this bot and would like an actual person.
indirect|return_product|This coat is nothing like what I hoped for and I don't intend to keep it. What now?
indirect|return_policy|I opened the headphones once. Am I stuck with them or is there still a window?
indirect|shipping_costs|Is there a basket total above which you drop the postage fee?
indirect|delivery_time|If I press buy tonight, would it be here by the weekend after next?
indirect|track_order|It's Thursday and I'm wondering what stage my sneakers are at.
indirect|refund_policy|Say I paid by card and you give me back the money, where does it land and how soon?
indirect|damaged_delivery|The mirror arrived and now I own about two hundred tiny mirrors.
indirect|wrong_item|Unpacked the box hoping for a tea set, found a fishing reel.
indirect|missing_item|The shelf is here but the bag of screws that should come with it isn't.
indirect|exchange_product|The helmet is too tight on me, I'd take the next size up in its place.
indirect|change_order|I put the old flat number on the order I sent an hour ago and it should say 14B.
indirect|payment_methods|I only have Apple Pay on me. Will your checkout take that?
indirect|return_product_in_store|I'm near your downtown shop this afternoon with the lamp I don't want, can I drop it there?
indirect|close_account|I don't plan on shopping with you any more and would like my profile gone.
indirect|recover_password|I've forgotten what I used to log in and the site won't let me through.
indirect|request_invoice|My accountant needs the bill for the desk I bought in May.
indirect|store_opening_hours|How late on Sundays can I come by the shop?
indirect|order_history|I'd like to look over everything I've bought from you since 2023.
ambiguous|refund_policy|Not asking for a refund, only what the rules are if I ever need one.
ambiguous|return_policy|I don't want to return the drill yet, I'm just checking how many days I would have.
ambiguous|track_order|I'm not cancelling, I only want to know if my desk has left the warehouse.
ambiguous|exchange_product|I don't want my money back, I want this vest in medium.
ambiguous|delivery_issue|It isn't damaged, it just never showed up, and it's five days past the date you gave.
ambiguous|payment_issue|The order isn't the trouble, it's that my card was billed and no confirmation followed.
ambiguous|cancel_order|I was going to change the colour, but actually just scrap the whole purchase.
ambiguous|wrong_item|Nothing was missing and nothing was broken, it's simply a different product from what I picked.
ambiguous|missing_item|The parcel is intact and the right one, though one of the two mugs isn't in it.
ambiguous|delivery_time|I haven't ordered yet, how long would a sofa normally need to reach me?
ambiguous|refund_status|I know your refund rules, what I'd like to know is how far along mine is.
ambiguous|request_refund|I'm past wanting a replacement, just give me what I paid.
ambiguous|return_product|A refund can wait, first tell me how to get these shoes back to you.
ambiguous|shipping_costs|I don't mind how long it takes, only how much the delivery charge is.
ambiguous|change_order|Don't cancel it, just take the socks off the order and leave the rest.
ambiguous|damaged_delivery|It came on time and it's the right model, but the corner is smashed in.
"""
rows=[]
for i,l in enumerate(LONG.strip().splitlines()):
    y,r,a,b=l.split('|')
    for pos,t in (('alone',r),('head',f'{r} {a} {b}'),('mid',f'{a} {r} {b}'),('tail',f'{a} {b} {r}')):
        rows.append(dict(id=f'u{i:02d}-{pos}',unit=f'u{i:02d}',slice='pos_'+pos,intent=y,text=t,request=r))
for i,l in enumerate(SHORT.strip().splitlines()):
    s,y,t=l.split('|'); rows.append(dict(id=f's{i:02d}',unit=f's{i:02d}',slice=s,intent=y,text=t,request=t))
p=pathlib.Path(__file__).parent/'unseen/cases.jsonl'; d=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows); p.write_text(d)
(p.parent/'sha256').write_text(hashlib.sha256(d.encode()).hexdigest()); print(len(rows))
