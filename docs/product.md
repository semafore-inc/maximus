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
- A mark goes around the real control if the app under it tells where that is. Otherwise it goes where the model saw it.
- If two controls fit equally well, such as two "Delete" buttons with the estimate between them, Maximus marks neither of them. It
  marks the place that the model saw.
- A mark can be for one word in a text, a cell, a whole row or a picture, and not only for a button.
- If something has to be scrolled to first, an arrow shows the way, and the mark goes around it as soon as it shows. Maximus does
  not scroll for a mark on its own.
- A mark moves along when its window moves or is scrolled. It hides while the control is covered, and goes when the control is gone.
  If no app says what is there, the mark goes when the window moves or changes its size, and after ten seconds at the latest.
  A note may stay longer, because the person may still be reading it.
- The bar says what is marked, such as "Here: View, then Appearance.", unless there is a better answer.
- Drawings go with the next request, with "clear that", with Escape, with Stop and when the connection is lost. The bar can remove
  them one by one. There is no X beside a drawing, because it would lie on the control next to it.
- Drawings lie above open menus, and a question lies above the drawings. A drawing never moves a question.
- It moves its own visible cursor, at a speed the person chooses.

## Taking over and stopping

- Moving the mouse or typing in another app pauses Maximus. It can carry on when the person pauses.
- Stop, or Esc twice within a second, ends the task at once.

## First run

1. Choose where it runs.
2. Allow Screen Recording, so it can see.
3. Allow Accessibility, so it can click and type. Without it, Maximus can still explain and point.
4. Allow the microphone, or skip it and type.
5. Choose the shortcut.
6. Give the first request.

## Settings

Shortcut, custom instructions, action speed, model speed, keep focus, memory reset, and where it runs.

## Deliberate differences

- **An approval never answers itself.** It waits for a clear yes and expires if what it describes has changed.
- **The person chooses the server**, including one they run themselves.
- **The look is our own.**

## Accessibility

Every function works by keyboard alone, by voice alone and without voice. The bar and approvals are exposed to
screen readers. Text size, contrast and reduced motion follow the system settings. Approvals have no time limit.
