# Simple chat composer — December 14, 2026

The conversation composer now follows the supplied reference image: one rounded
dark input bar with **+**, an automatically expanding prompt, a native model
selection pill and an accessible icon Send button. Implementation `d409469` is
applied to the running web application; the served App/component/CSS were checked.

The **+** menu contains Text, Create image, Create video, Deep research, Create
music and file attachment. Task changes preserve the written prompt, select Auto
and show compatible model choices. Selecting Deep research requests advanced
research routing; an available brief fallback is labeled as a research brief.
Users can select a specific compatible model explicitly. Difficulty and detailed
settings/model information are under collapsed Options.

Maximum credits, blocking input errors, preparation progress and any external
provider consent remain available before submission. Video duration, reference
sources, compatible-copy guards and editable planning/approval stay available
below the bar. No decorative voice-recording control was added. Existing chat
IDs, history, continuation, quotes and admission behavior remain in use.

The tools menu supports keyboard navigation, Escape/focus return, Tab and outside
click dismissal. The prompt preserves Enter, Shift+Enter and IME behavior,
automatically grows to a bounded height, and scrolls longer text. Mobile and
enlarged text layouts reflow the controls.

## Verification and deployment

- **43 Chromium chat cases passed**, including eleven new composer cases and
  the existing chat creation, history, continuation, recovery, video proposal
  and reference-copy cases.
- **54 existing Auto/video-guidance browser cases passed.**
- **1,120 web unit tests**, TypeScript and the production build passed.
- The new composer passed an automated WCAG 2 A/AA scan at a 390-pixel viewport
  with enlarged root text. Long-text scrolling, file-picker access, model
  filtering, explicit model submission, advanced Deep Research binding,
  validation, keyboard handling and submission locking were verified.

Browser service/model receipts are intercepted synthetic fixtures; those tests
make no real model or main-application requests. During implementation they found
menu dismissal, repeated warnings and ResizeObserver notification issues, all
fixed in the accepted run. The invalid-Unicode fixture constructs its input
inside the browser because protocol strings normalize lone surrogates.

The actual running web server returns the new App, component and CSS. All
**18 original service processes** retain their identities and remain alive.
The main runtime file and both native GPU model containers' IDs, images,
configuration contents and startup epochs match the baseline. No service/model
restart, GPU profile change, model request, customer credit charge or main
application database write was needed. The user's existing stash is preserved.

The build retains its existing large-bundle advisory. Native model quality,
external hosted-provider acceptance and independent human screen-reader testing
were outside this presentation change. GitHub CI repair/waiting was not done.

[Verification summary](../../artifacts/verification/chat-composer-20261214/summary.json)
contains source/evidence hashes. The previews below render the actual App with
synthetic fixtures, without private chat content.

[Default composer](../../artifacts/verification/chat-composer-20261214/default.png)
· [Tools menu](../../artifacts/verification/chat-composer-20261214/tools-menu.png)
