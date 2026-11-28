# JARVIS HUD panels

A `ui.layout` is `{mode, accent, panels:[{id,type,title,span,rows?,data,actions?}]}` (CONTRACT section 5).
`span` 1-3 columns of a 3-column grid; optional `rows` (default 1, timeline 2). Unknown `type` renders as text. Sending only `{mode}` (no panels) renders that mode's default skeleton (empty states) for: chat, focus, planner, health, study, control, briefing. Panels with the same `id` and identical content are kept (no re-animation); changed ones re-render in place. Hebrew renders RTL automatically (`dir=auto`). Every panel may carry `actions:[{id,label}]`; clicking sends `ui.event {panel_id, action:id, payload:{}}`. All schemas accept `data.empty` (string) as the empty-state text.

## text
`{markdown}` or `{text}`. Markdown subset: `#`-`###` headings, `**bold**`, `*italic*`, `` `code` ``, fenced code, `-`/`1.` lists, `>` quotes, `---`. No HTML, no links.

## list
`{ordered?:bool, items:[ "string" | {label, detail?, value?, tag?, state?:"ok"|"warn"|"alert", level?:int} ]}`

## timeline
Day schedule. `{start:"07:00", end:"22:00", now?:"HH:MM", events:[{start:"HH:MM", end:"HH:MM", title, location?, kind?:""|"focus"|"warn"|"alert"}]}`. Range defaults to the events' span rounded to whole hours.

## metric
`{value, unit?, label?, delta?:string, trend?:"up"|"down"|"flat", sub?, state?:"ok"|"warn"|"alert"}`

## gauge
Ring gauge. `{value, min?=0, max?=100, unit?, label?, target?:number, state?, thresholds?:[{upto:number, level:"ok"|"warn"|"alert"}]}`. Colour comes from `state`, else the first threshold with `value <= upto`.

## chart
Hairline line chart. `{series:[{name?, points:[number]}], x_labels?:[string], min?, max?, target?:number}` (or `{points:[number]}`). Up to 3 series; at least 2 points each.

## table
`{columns:[ "Label" | {key,label,align?:"right"} ], rows:[ [cells] | {key:value} ]}`. Numbers right-align. Grades must be 0-100.

## checklist
`{items:[{id, label, done:bool, due?:string, late?:bool}]}`. Clicking sends `ui.event {panel_id, action:"toggle", payload:{item_id, done}}`.

## code
`{code, language?, filename?}` monospace with line numbers.

## confirm
Inline approval card (the core's `confirm.request` event already gets a full-screen modal; use this only for non-tool questions). `{id, summary, risk?, args_preview?}`. Buttons send `confirm.response {id, approved}`.

## gesture
Live Gauntlet readout fed by `gesture` events. `{armed?:bool, mappings?:[{gesture, label}]}`; a mapping highlights when its gesture fires.

## media
`{kind?:"image"|"video"|"audio", src?, caption?, now_playing?:{title, artist?, position?, duration?}}`. `src` must be a `data:`/`blob:` URL or `http://127.0.0.1:...`; anything else is blocked by CSP and shown as blocked.
