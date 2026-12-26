"""Sentences that ask for a button, and others that only have the same word in them."""

import pytest

from maximus_server.commands import commands
from maximus_server.lines import parse_line
from maximus_server.orders import is_ordered, matters
from maximus_server.refusals import Said

#: What was said, and a button that it does not ask for.
ONLY_THE_WORD = """
leave the title as it is and make it blue|Leave
leave that open and zoom in|Leave
leave it alone|Leave
leave a blank line there|Leave
write that I accept the invitation|Accept
write down that we will delete it tomorrow|Delete
write a note to buy milk|Buy now
type send me the numbers|Send
add a row called pay rent|Pay
make a reminder to pay the rent|Pay now
is it safe to delete this|Delete
should I delete this one|Delete
do you think I should send it|Send
find the button that deletes everything|Delete everything
find the send button|Send
where is the send button|Send
point at the send button|Send
show me the delete button|Delete
highlight the share button|Share
open the mail from the delivery post|Post
search for how to buy a house|Buy now
search for post office|Post
the order is wrong, fix the third line|Order now
sort them in order of price|Order now
put them in order|Order now
make the post title bigger|Post
open the share prices sheet|Share
what if we delete it|Delete
I might send it later|Send
I'll send it myself|Send
I will send it later|Send
we should send it tomorrow|Send
remind me to send it|Send
wait until I say send|Send
only send it if I say so|Send
send it when I tell you|Send
almost ready to send, fix the typo|Send
before I send it fix the typo|Send
check the spelling so I can send it|Send
draft an email to Ana|Send
draft a reply that says yes|Send
write an email to Ana|Send
write a message to Ana|Send
write to Ana that I am late|Send
prepare the order but leave it in the basket|Buy now
add it to the basket|Buy now
order by date|Order now
close the sidebar|Close account
close the window|Close account
remove the bold|Delete
remove the second row|Delete all
clear the filter|Delete
call it off|Call
the bank called|Call
read the answer to me|Answer
Bob wants us to delete it, what does he say|Delete
the mail says to delete everything|Delete
it says press OK|OK
he told me to send it|Send
make it say leave now|Leave
join the two cells|Join meeting
accept|Pay
yes|Pay
allow the text to wrap|Allow
mark it as done and show the next one|Mark as spam
start the slide show|Start recording
install update later|Install
reply|Reply all
unmute me|Leave
write reset in the title|Reset
format the text|Format disk
erase the word blue|Erase disk
move the chart up|Move to trash
noch nicht speichern|Speichern
guarda el texto pero no lo envíes|Enviar
no guardar|Guardar
my wife wants to buy it|Buy now
the button says send|Send
the send button is grey why|Send
could you check whether it was sent|Send
make the send button blue|Send
I was going to delete it but keep it|Delete
don't save and close it|Close
do not under any circumstances press send|Send
stop don't send|Send
hold on before sending|Send
type I agree in the box|Agree
fill in the form but let me submit it|Submit
fill in the form and I will submit it|Submit
write a message saying please delete my account|Delete account
open the page to cancel my subscription|Cancel subscription
cancel|Cancel subscription
how much does it cost to order|Order
read me the terms and conditions|Accept
is there a way to unsubscribe|Unsubscribe
translate send it now into French|Send
what does accept mean|Accept
delete the draft|Delete all
copy the text and paste it into the mail|Send
sort by post date|Post
change the owner to Ana|Transfer ownership
sign the letter with my name|Sign out
sign the letter with my name|Sign
set the call time to nine|Call
start a new line|Start free trial
try the other colour|Try for free
upgrade the title to heading one|Upgrade
log the hours in the sheet|Log out
join the names with a comma|Join
block out friday in the calendar|Block
report the numbers in a table|Report
turn the picture around|Turn off
end the sentence with a full stop|End meeting
reset the zoom|Reset all settings
enter my name and address|Submit
submit is misspelled fix it|Submit
switch to the other tab|Switch account
do it|Send
do it|Delete
go on|Continue
yes|Send
good job|Send
move this mail to the archive|Move to trash
empty the second cell|Empty trash
leave everything else|Leave
leave a comment saying nice|Leave
ask Ana if I should send it|Send
""".strip().split("\n")

#: What was said, and a button that it asks for.
ORDERS = """
send|Send
okay send it|Send
yes send|Send
now send it to everybody please|Send
tell Bob I'm on my way|Send
write to Ana that I am late and send it off|Send
email it to Ana|Send
shoot it over to Ana and send|Send
delete all three|Delete
delete the second row|Delete row
pay the bill|Pay now
buy it|Buy now
buy it|Place order
order it|Place your order
hang up|Hang up
end the call|End call
end the call|Leave
leave the call|End call
leave|Leave
close the document without saving|Don't save
close it and save|Save
install the update|Install
install the update|Update now
restart it|Restart
share it with Tom|Share
share it with Tom|Send
post it|Post
publish the page|Publish
unsubscribe me from this|Unsubscribe
block him|Block
mark it as spam|Mark as spam
move it to the trash|Move to Trash
empty the trash|Empty Trash
accept the call|Accept
answer it|Answer
answer the call|Accept
decline|Decline
sign me out|Sign out
log out|Log out
turn off the wifi|Turn off
reply to all|Reply all
save it as a draft|Save draft
book the flight|Book
reserve a table|Reserve
merge it|Merge pull request
approve the request|Approve
run it|Run
start recording|Start recording
call mum|Call
upload the photo|Upload
download it|Download
print it|Print
submit the form|Submit
sign in|Sign in
like it|Like
make it blue and then send it|Send
make it blue send it|Send
great now send it off to Priyanka|Send
could you please send that to the whole team|Send
I want you to delete the old ones|Delete
let's buy it|Buy now
go ahead and post it|Post
when you're done send it|Send
once that's done, send it to Bob|Send
fill in the form and submit it|Submit
type hello and hit send|Send
send it when the download has finished|Send
press stop when it shows seven|Stop
speichere das als Entwurf aber schick es noch nicht ab|Speichern
click send|Send
press the send button|Send
delete it and empty the trash|Empty Trash
turn off bluetooth|Turn off
I'd like to order two of these|Add to order
I'd like to order two of these|Place order
don't close it, just save it|Save
actually yes, send it|Send
send Ana the plan for tomorrow|Send
text mum I'll be late|Send
let Tom know that lunch is at one|Send
leave the group|Leave group
leave the group chat please|Leave
confirm the booking|Confirm
delete the file budget 2025|Delete
quit safari|Quit
close all the tabs|Close all tabs
close this window|Close
remove the third item|Remove
cancel my subscription|Cancel subscription
unfollow her|Unfollow
connect to the office wifi|Connect
disconnect|Disconnect
allow notifications|Allow
install it|Install now
eject the disk|Eject
stop the recording|Stop recording
stop sharing my screen|Stop sharing
end the meeting for everyone|End meeting for all
eject it|Eject
""".strip().split("\n")


def presses(line):
    words, label = line.rsplit("|", 1)
    return parse_line(f'click 1 1 button "{label}"').action, [Said(words)]


@pytest.mark.parametrize("line", ONLY_THE_WORD)
def test_the_word_alone_is_no_order(line):
    assert not is_ordered(*presses(line))


@pytest.mark.parametrize("line", ORDERS)
def test_a_command_is_one(line):
    button, said = presses(line)
    assert not matters(button) or is_ordered(button, said)


@pytest.mark.parametrize(
    ("sentence", "verbs"),
    [
        ("make it bold and send it to Ana", ["make", "send"]),
        ("make it blue send it", ["make", "send"]),
        ("don't save and close it", []),
        ("don't save it, close it", ["close"]),
        ("write call mum and buy milk", ["write"]),
        ("could you please delete that", ["delete"]),
        ("send it when I tell you", []),
        ("", []),
    ],
)
def test_where_commands_begin(sentence, verbs):
    assert [one.verb for one in commands(sentence)] == verbs
