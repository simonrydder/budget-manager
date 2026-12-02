# Budget Manager – Design

Requirements are in [requirements.md](requirements.md). This document describes how the app
meets them and records the decisions taken along the way. The old spreadsheet only showed where
the budget came from; the requirements are the source of truth.

## Decisions

| Question | Decision |
|---|---|
| Accounts | Customisable. Four to start with: **NemKonto**, **Budget**, **Food** and **Savings**. The NemKonto always exists and cannot be deleted. |
| General Savings | Not a separate bank account: it is the part of the **savings account** not set aside for a savings goal. Exactly one account holds it (Savings by default; it can be moved). |
| Expenses | Defined in the app: name, amount, first due date and frequency, type, category and account. They can be dragged between categories (or accounts) on the expenses board, where each card shows what the expense takes a month, its next payment and when, a bar for how much of it is there, and whether that is on track or short against the plan (a running budget shows what is left this month). A food budget is just a running expense linked to the Food account. |
| Expense types | **Fixed**: the same amount on its due date (rent, insurance). **Variable**: a bill on its due date whose amount varies (power, heating). **Running**: spent bit by bit through the month (food, fuel); monthly from the 1st, no due date. Only fixed expenses are topped up automatically. Expenses cannot use the NemKonto. |
| Everyday spending | The NemKonto is also the everyday account: what it keeps after a month-end (between X and Y) is the money for everyday spending with its card. Step 3 of each month-end asks what was spent from it, or easier its balance at the end of the last day, from which the app works it out; the month-end then refills it to between X and Y. The forecast and the monthly totals expect the average of the last six month-ends that recorded it. Until there are three, the rough amount from the setup or Settings counts for the missing ones, and the first month-end after a start in the middle of a month is left out because it covers only part of that month. |
| Interest | Every account can receive (or pay) interest. It is entered per account at each month-end, with the income, and counts as if it had arrived on the NemKonto, so the next transfer to that account is smaller. |
| Month-end routine | On the last day of a month (or a few days later, reading the bank as it stood that day): enter next month's income (it arrives during the month) and the interest received, that month's actual spending, then make the transfers. |
| Bank days | Danish bank closing days (weekends, the Easter days, Ascension Day and the Friday after, Whit Monday, 5 June, 24–26 and 31 December, 1 January) are in `engine/bankdays.py`. Standing orders leave on the last bank day (or the first bank day of the next month); a payment due on a closing day is drawn on the next bank day. An expense can be paid on the first or last bank day of its months (`Expense.due_day`, `Schedule.day`): `first_due` then only gives the first month. |
| Standing orders | An account can have a standing order: a fixed amount the bank sends from the NemKonto on the last bank day of every month, or on the first bank day of the next month (`Account.standing_order_day`). One on the first bank day goes out after the month-end, so `services.nemkonto_day` leaves it on the NemKonto. Its edit page suggests the contributions its expenses get at the next month-end (`services.suggested_standing_orders`), which stay the same through a saving period. The month-end still works out the whole transfer; Transfers shows only the rest to send (or to send back), and a transfer the standing order covers in full is done by itself. |
| Overdrafts | When an account goes below zero, the bank may move money to it from another account by itself. It is recorded under Balance as a move that is already made (`Move.Type.OVERDRAFT`), from the NemKonto (the default) or the account holding General Savings to the account that went below zero: to its only expense, the one chosen, or General Savings (`services.money_for`). |
| Forecast | Uses expected amounts for everything not yet entered. |
| Budgets | Several budgets (for example private and a company), each with its own accounts, expenses, income and month-ends. A budget is shared with the people chosen in its settings; they all see and edit the same data. Budgets can be created from scratch or copied. |
| Setup | A five-step checklist per budget: accounts with today's balances, expenses, a summary of what they cost, income, then the transfers that start the budget. |
| Interface | English. Amounts as plain numbers like `1.234,56`, no currency. |
| Layout | A dashboard (menu on the left, status first) with the setup and the month-end as step-by-step checklists. The menu is grouped: Overview, Month-end, Balance · Expenses, Income, Accounts · Forecast, History · Settings, Budgets, People. Below 900 pixels the menu becomes a bar at the top. |
| Window sizes | Columns follow the width of the page content, not the window (CSS container queries on `.main`, with a window-width fallback for old browsers), so a page next to the menu on an iPad or in half a screen switches to one column instead of squeezing two. Wide tables hide their least important columns on a phone. Every page is checked at 390, 640, 768, 820, 1024, 1180 and 1440 pixels for sideways scrolling. |
| Links | Names in lists and tables open their page but look like text (`a.item`); only actions look like links or buttons. |
| Login | Required on the home network: anyone on it could otherwise open the budget. Each device stays logged in for a year. In *this computer only* mode (`BUDGET_LOCAL_ONLY=1`, used by `BudgetManager.cmd`) the app listens on `127.0.0.1` only and signs every request in as one person, so there is no login page, Log out or People. |
| Updates | The home server follows the `prod` branch: the launcher checks it every 5 minutes and restarts the app with a new commit; **Update now** asks for it at once. The one-file copy updates when it starts. See [Running and updating](#running-and-updating). |
| Versions | Semantic Versioning in `pyproject.toml`, read at run time with `importlib.metadata`, shown in the footer and Settings with the commit. Every change to `prod` raises it and adds a `CHANGELOG.md` entry; a new first number means something must be done by hand, and the one-file copy asks before installing it. When CI passes on `prod`, a new version becomes a GitHub release (tag `v<version>`, notes from `CHANGELOG.md`). Settings looks up the newest version on GitHub (at most every 10 minutes) and says when one is out. |

## Architecture

```mermaid
flowchart LR
  B[Browser on the home network] -->|HTTP| W[Waitress]
  W --> M[Local-network check]
  M --> DJ[Django views and templates]
  DJ --> S[ledger.services]
  S --> E[engine: pure Python rules]
  S --> DB[(SQLite file)]
```

| Part | Choice | Why |
|---|---|---|
| Web framework | Django 5.2 | Login, sessions, CSRF protection, forms and migrations built in. |
| Server | Waitress + WhiteNoise | Pure Python, runs anywhere, serves static files itself. |
| Storage | SQLite in `BUDGET_DATA_DIR` | Local, one file, easy to back up. |
| Money | Whole hundredths (øre) | No rounding errors. |
| Rules | `budget_manager.engine` | No Django imports, so every rule is unit tested on its own. |
| Charts | SVG drawn on the server | No JavaScript chart library; works offline. |
| JavaScript | One small file | Only for conveniences (drag and drop, live balances, fill buttons, copy). Every page works without it. |
| Local only | Middleware checks the connecting address against private ranges and Tailscale's `100.64.0.0/10`; login required everywhere except in this-computer-only mode | The app refuses the internet even if a port is forwarded by mistake. |
| Budgets in the address | Every page of a budget lives under `/b/<id>/` (`ledger/scope.py`) | The middleware strips the prefix before Django resolves the URL and sets it as the script prefix, so views and templates are unchanged and every link they build stays in the same budget. Two tabs on two budgets never mix them up. A page opened without a budget goes to the last one used. |

## Setting up a budget

A new budget (or a copy of only the setup) starts with **Set up** in the menu. Each step opens
once the one before it is done; earlier steps can be changed at any time until the first
month-end.

1. **Accounts**: today's bank balance of every account, the NemKonto minimum and maximum, and
   roughly what is spent from the NemKonto in a month. Accounts can be added, renamed or removed
   here.
2. **Expenses**: added one at a time with the essentials (amount, frequency, next due date,
   account, category, type). Categories can be added, renamed and removed on the same page. The
   next one starts with the same account, category
   and frequency.
3. **Summary**: what the expenses cost a month, per category and per account. A repeating
   expense counts as its amount divided by its interval, a one-off goal as its amount spread
   over the months until it is due.
4. **Income**: the expected income, compared with the expenses.
5. **Transfers**: per expense, what should have been set aside at the start of the current
   month so the monthly amount is the same from the first month-end on (a yearly 1.200 due in
   two months should already hold 1.000; a payment due this month must be there in full; a
   one-off goal keeps what is already saved for it). These amounts are not adjustable, also
   when starting again: the money moved at the start is what keeps the transfers steady. Fixed payments follow their due
   dates (due before today: paid; later: still on the account); only running expenses, like
   food, ask what has been spent so far this month. Each account's surplus or shortage is
   evened out through General Savings; the page lists those bank transfers and previews the
   first month-end, which shows per account the usual monthly amount next to what is sent.
   Running budgets have two linked fields, **Spent so far** and **Left**; typing one fills in the other.
   Recalculating only previews. **Start the
   budget** saves the starting point, and the overview keeps showing the transfers until they
   are marked done. The setup is then the ground truth: anything that was waiting under Balance
   is dropped, since today's bank balances already hold it, and an expense that has ended gets
   nothing set aside. Top-ups from General Savings are only offered once the budget is started.
   A running budget always covers the month the budget is started in.

The first month-end then asks for the rest of the current month's spending.

## The month-end

A **budget month** is the month whose payments a transfer pays for. The transfers for May are made
on 30 April, funded by the income that arrives during April. Each payment belongs to the month of
its due date, so an expense's due date should be the day the bank draws it. The checklist on
30 April, or a few days later reading the bank as it stood at the end of 30 April:

1. **May income**: what arrived on the NemKonto during April, whatever the day, and below it the
   April interest per account (negative if paid; empty counts as 0).
2. **April spending**: what each expense actually cost in April, and what was spent from the
   NemKonto itself. Fixed payments that were due in April are filled in with their expected
   amount (`row.suggested`); variable and running expenses stay empty, since only the person
   knows what they cost, and payments from before the budget was started are left out because
   the setup settled them. Expenses that were not due and have nothing entered fold into
   "N more, not due". Every row, the NemKonto's too, has two linked fields: **Spent** and
   **Balance after** (`_balance_after.html`, `data-balance-of` / `data-start` in `app.js`).
   Typing either works out the other from what there was; only Spent is saved. Without
   JavaScript the balance is only shown. An expense starts from what it had after the last
   month-end plus the moves made since (an overdraft the bank covered, for example). For the
   NemKonto the balance is the one at the end of 30 April, before the month-end's own transfers
   (`services.nemkonto_day`): what it had after the last month-end, plus the income and its own
   interest from step 1, plus refunds that landed on it and still wait, minus the
   standing orders and the overdrafts the bank covered from it. Only totals matter, so it does
   not matter when the income came or the card was used. That is why income and interest come
   first.
3. **Transfers**: the app computes one net transfer per account; tick them off as they are made.
   With a standing order, only the rest is shown (`Transfer.standing_order`, `Transfer.rest`).
4. **Check and close**: compare the balances with the bank (optional), then close. Closing
   freezes the month. Payments due on a closing day at the very end of the month are drawn in
   the next one (`services.late_payments`); the page lists them, since the bank shows that much
   more until then.

The forecast counts the moves waiting under Balance as made with the next month-end's transfers
(`services.with_waiting_moves`), like the month-end itself, so they agree.

`MonthClose.step` records how far the checklist has come; `STEPS` in `views/month_end.py` numbers
the pages, so each page and the step bar agree. **Undo step N** lowers it by one and
opens that step again; what was entered stays. The latest closed month-end can be **reopened**
(from its page, and right after closing from the next month-end), which deletes its frozen
lines and transfers so it can be closed again.

### Rules (engine/close.py)

For budget month *B*:

1. **Fixed expenses that paid more than planned** last month, or are below zero, are topped up
   from General Savings back to their planned balance (at least zero). The contributions follow
   the planned balance, so money already saved for the next payment that an unplanned payment
   took would otherwise never be rebuilt. Above zero only what the unplanned payments took is
   put back, so money returned to General Savings stays there.
   If the payment in a due month cost more than expected, the expected amount is raised to the
   real cost, unless it cost about two or more times as much (within 2%): that is several
   payments in the month (a due date moved from the 1st to the last day of the month before).
2. **Contribution per expense**: each saving period (the transfers up to a payment) uses one
   fixed amount, `(amount − planned balance at the start of the period) / transfers in the
   period`, rounded up to whole units. The transfer is the same every month, so it can be a
   standing order; rounding up overshoots a little (66 a year is saved as 12 × 6) and the next
   period starts from what is left. If the amount changes, the missing money is caught up by the
   due date (the 500 → 600 example). Monthly payments are topped up exactly. Expenses whose end
   date has passed get nothing.
   The *planned* balance assumes every payment cost what was expected, so actual deviations never
   change the contributions: the actual balance of a variable expense may go below zero or build
   up, and a fixed expense that paid more than planned is handled by rule 1.
3. **Transfer per account** = its contributions − interest that landed on it (+ top-ups).
4. **NemKonto**: what it held after the last month-end, minus what was spent from it, plus the
   income, minus the transfers, is kept between the minimum X and maximum Y.
   Above Y the excess goes to General Savings; below X the difference comes from General Savings.
   If General Savings cannot cover it there is a warning and the NemKonto may end below X. If it
   would end below 0, the person chooses which expenses or savings goals to take the money from
   (a *cover*); later contributions rebuild them.
5. All movements are netted, so each account gets one transfer from (or to) the NemKonto.

### Balancing between month-ends

Money can move between General Savings and the expenses on any day, not only at a month-end. Each
move waits on the **Balance** page until its bank transfer is made:

| Move | Effect |
|---|---|
| **Fill** a new expense | It gets what its steady monthly amount would already have saved (600 a year due in two months: 500 now, then 50 a month). This counts towards the plan. Without it, the first payment is split over the months left (300, 300, then 50). |
| **Top up** an expense | Chosen on its edit page, for example a variable expense that stayed below zero. Does not change the plan. |
| **Return** money to General Savings | Chosen on the expense's page. An **ended** expense returns what is left by itself, once its last payment has been entered. |
| **Refund** | Money that came back (for example a surplus from the insurance company) goes to General Savings, or to an expense on the account it belongs on. `PendingMove.legs` says what arrives on each account: a refund leaves the account it arrived on. |

The page nets the waiting moves into one bank transfer per account: what an account sends goes
straight to an account that receives, the rest to or from the account holding General Savings. **Transfers made** records them (table `Move`, with the budget month of the next
month-end) and the balances update at once. A move can be undone until the next month-end. In
the engine a made move is an `Adjustment` on the expense: it changes the actual balance, and a
filling also the planned balance.

Moves still waiting at the next month-end go with its transfers: `plan_next_close` counts them
in the state (General Savings and the expense adjustments, with the month-end's budget month)
and passes the net amount per account to `plan_close` as `moves`. Each account's transfer gets
that amount, and the transfer to the account holding General Savings the opposite (a refund on
the NemKonto only reaches that one). Closing records the moves as made with that month-end
(`Move.close`) and stores the part in `Transfer.moves`; reopening it puts them back to waiting.
If General Savings would end below zero, the month-end cannot be closed until some are
cancelled.

When expenses on average need more than the expected income (a repeating expense counts as its
amount divided by its interval), adding or changing an expense or income shows a warning, also on
the overview: how much General Savings pays each month and the month it runs out.

The forecast (engine/forecast.py) runs the same close forward, assuming expected income, expected
spending and no interest for everything not yet entered.

**Coming up** on the overview takes the next payments from the forecast. A payment is *ready*
when the expense holds its amount now, *on track* when the balance after the month-end before its
due month will hold it, and *short* only when even the planned transfers leave it below the
amount. The first 10 are shown; the rest are behind "Show N more".

## Running and updating

| | `BudgetManager.cmd` | Home server (`scripts/windows`) | By hand |
|---|---|---|---|
| Code | Installed with `uv tool install` from the `prod` zip on GitHub | A git clone that follows `prod` | A git clone |
| Listens on | `127.0.0.1` only | All interfaces; firewall open for private networks and Tailscale | `BUDGET_HOST` |
| Login | None (`BUDGET_LOCAL_ONLY=1`) | Yes | Yes |
| Data | `%USERPROFILE%\BudgetManager` | `%USERPROFILE%\BudgetManagerData` | `BUDGET_DATA_DIR` |
| Updates | At start; asks before a major one | Every 5 minutes and on **Update now** | `git pull` |

**One file.** `BudgetManager.cmd` (kept with Windows line endings) installs uv if needed, then
runs `budget-manager check-update`, which compares the installed version with `pyproject.toml` on
`prod` (`BUDGET_UPDATE_SOURCE`) and exits with 0 (up to date), 3 (an update), 4 (a major update,
after printing its `CHANGELOG.md` entries) or 1 (could not check). On 3 it reinstalls, on 4 it asks
with `choice`, on 0 and 1 it starts what is installed. A second start while the app runs only
opens the browser.

**Launcher.** `install-nightly-task.ps1` registers a scheduled task that runs `run-budget.ps1` when
Windows starts (and, with `-At`, every night), and adds the firewall rules. `run-budget.ps1`:

1. stops the server it started before (`server.pid`, only if that process is still the server),
   and any `budget-manager … serve` still listening on the port, for example one whose launcher
   stopped;
2. copies `budget.sqlite3` to `backups\budget-<date>-<time>.sqlite3`, keeping the newest 30;
3. fetches `prod`, resets the clone to it and runs `uv sync`;
4. starts `budget-manager serve` with `BUDGET_UPDATER=1`, `BUDGET_CHECK_MINUTES` and
   `BUDGET_COMMIT`, and waits until it answers;
5. if it does not, goes back to the commit that ran before and writes it to `update.failed`, so the
   checks skip that commit until a newer one (a revert) arrives;
6. then loops: every `-CheckMinutes` it compares the clone with `origin/prod`, and every few seconds
   it looks for `update.request`, which the **Update now** button (`POST /settings/update/`) and
   `update-now.cmd` leave in the data folder. Either stops the server it started and starts again
   at step 1.

PowerShell keeps running the script it read at start, so when an update changes `run-budget.ps1`
itself the running launcher starts the new script (passing `-PreviousCommit` for the rollback)
and exits. Native commands run through `Invoke-Native`, which turns a non-zero exit code into an
error without letting PowerShell treat their messages on stderr as failures. Everything is
written to `logs\launcher.log`; the app's output goes to `logs\server.log`.

Settings → App version shows the end of `launcher.log`, warns when `update.failed` is there (a
newer version did not install or start), and when an `update.request` is still there after two
minutes: the launcher looks every few seconds, so it is not running and the app runs on without it.

## Data model

```mermaid
erDiagram
  BUDGET ||--o{ ACCOUNT : has
  BUDGET ||--o{ EXPENSE : has
  BUDGET ||--o{ MONTH_CLOSE : has
  BUDGET }o--o{ USER : "shared with"
  ACCOUNT ||--o{ EXPENSE : "holds money for"
  CATEGORY |o--o{ EXPENSE : groups
  EXPENSE ||--o{ SPENDING_ENTRY : "actual per month"
  INCOME_SOURCE ||--o{ INCOME_ENTRY : "actual per month"
  ACCOUNT ||--o{ INTEREST_ENTRY : "per month"
  MONTH_CLOSE ||--o{ CONTRIBUTION_LINE : "one per expense"
  MONTH_CLOSE ||--o{ TRANSFER : "one per account"
  MONTH_CLOSE ||--o{ DECISION : covers
  EXPENSE ||--o{ MOVE : "between month-ends"
```

| Table | Holds |
|---|---|
| `Budget` | Name, the people who can use it, first budget month, NemKonto minimum and maximum, expected everyday spending from the NemKonto (`everyday_spending`), starting balances of the NemKonto and General Savings, forecast length, how far the setup has come (`setup_step`) and the start transfers still to be marked done. Accounts, categories, expenses, income, corrections, month-ends and moves each belong to one budget. |
| `Account` | Name, role (`nemkonto`, `savings` that holds General Savings, or `normal`) and the bank balance entered in the setup. |
| `Category` | Name and order. |
| `Expense` | Amount, first due date, an optional different amount for the payment on the first due date, frequency in months (0 = once), end date, type (fixed, variable or running), account, category, starting balance, first month with a contribution. |
| `IncomeSource` | Expected amount, first month, frequency, last month. |
| `SpendingEntry`, `IncomeEntry`, `InterestEntry` | What actually happened, one row per month. |
| `MonthClose` | One per budget month: status (in progress or closed), the checklist step reached, the transfers ticked off, what was spent from the NemKonto, the NemKonto and General Savings flow, notices. |
| `ContributionLine` | Frozen per expense and month: contribution, expected payment, top-up, cover, release, amount change. |
| `Transfer` | The net transfer per account, and whether it has been made. |
| `Decision` | Covers chosen for a month-end. |
| `Move` | Money moved between General Savings and an expense, or a refund, between month-ends. |
| `BalanceCorrection` | Manual corrections of the NemKonto or General Savings (for example a bank fee). |

Balances are never stored; they are derived from the starting balances, the frozen lines and the
entries. Past months keep their frozen values when a plan changes.

### Importing bank statements later

Spending, income and interest are stored per month, separately from the rules. An import would add
a `BankTransaction` table with the raw lines (date, text, amount, account, a unique reference to
avoid duplicates) and a screen to assign each line to an expense, income source or interest. The
assigned lines are summed into the existing monthly entries, so nothing else changes.
