# Product

The first version should feel as close as possible to how Skydive works today, with our own name, visual design and
code. OpenAI describes that behaviour in its [documentation](https://learn.chatgpt.com/docs/features/skydive),
[help article](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) and
[launch post](https://openai.com/index/meet-skydive/). Mac comes first, then Windows.

## The bar

A small bar opens at the top centre of the screen and can be dragged to either top corner.

```
Idle       ( ) Ask or show me...                 [mic] [settings]
Listening  (~) "turn this into a bar chart..."   [mute]    [Stop]
Working    (>) Moving the legend                           [Stop]
Review     (!) Send this email?                 [Review]   [Stop]
Paused     (=) You took over                    [Resume]   [Stop]
Offline    (x) Connection lost. Nothing is running         [Retry]
```

- The shortcut opens the bar. Pressing it again minimises it. The default is Control+Space.
- Stop ends the task and leaves the bar open.
- Every state has an icon and words, never colour alone.
- It always shows whether the microphone is on, and where the screen is being sent.

## Talking and typing

- The microphone stays on until it is muted. Command+D switches between voice and typing.
- Work starts while the person is still speaking.
- There is no separate step for a correction. "Keep the bar chart, but put the legend on the right" changes the
  legend and leaves the finished chart alone.
- The person can type to Maximus while it works in other apps.

## On the screen

- Replies are short text on the screen. The first version does not speak.
- It can point, circle, draw arrows and write notes. Clicks pass through to the app underneath.
- A drawing has a small X to remove it. "Clear that" works too.
- It moves its own visible cursor, at a speed the person chooses.

## Taking over and stopping

- Moving the mouse or typing in another app pauses Maximus. It can carry on when the person pauses.
- Stop, or Esc twice within a second, ends the task at once.

## First run

1. Paste a key for the model and pick one, or choose a server of one's own.
2. Allow Screen Recording, so it can see.
3. Allow Accessibility, so it can click and type. Without it, Maximus can still explain and point.
4. Allow the microphone, or skip it and type.
5. Give the first request.

## Settings

Where it runs, the model, its key and the limit for a day, the shortcut, custom instructions, action speed, keep focus, hidden
apps, memory reset, and which versions run.

## Deliberate differences

- **An approval never answers itself.** It waits for a clear yes and expires if what it describes has changed.
- **The person chooses the server**, including one they run themselves.
- **The look is our own.**

## Accessibility

Every function works by keyboard alone, by voice alone and without voice. The bar and approvals are exposed to
screen readers. Text size, contrast and reduced motion follow the system settings. Approvals have no time limit.
