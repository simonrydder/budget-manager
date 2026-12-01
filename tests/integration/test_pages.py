from datetime import date

import pytest
from freezegun import freeze_time
from django.contrib.auth import get_user_model
from django.test import Client

from budget_manager.ledger import services
from budget_manager.ledger.models import Category, Expense, SpendingEntry
from budget_manager.web.middleware import is_allowed, parse_networks

from .test_month_end import month_end

pytestmark = pytest.mark.django_db


def test_login_is_required(user):
    anonymous = Client()
    response = anonymous.get("/accounts/")
    assert response.status_code == 302
    assert response.url == "/login/?next=/accounts/"
    assert anonymous.get("/login/").status_code == 200


def test_first_visit_creates_the_first_login(db):
    visitor = Client()
    assert visitor.get("/login/").url == "/setup/"
    response = visitor.post(
        "/setup/",
        {
            "username": "sam",
            "first_name": "Sam",
            "password1": "correct horse battery",
            "password2": "correct horse battery",
        },
    )
    sam = get_user_model().objects.get(username="sam")
    budget = sam.budgets.get()
    assert budget.name == "My budget"
    assert set(budget.accounts.values_list("name", flat=True)) == {
        "NemKonto",
        "Budget",
        "Food",
        "Savings",
    }
    assert response.url == f"/b/{budget.pk}/start/"
    page = visitor.get("/", follow=True)
    assert page.redirect_chain[-1][0] == f"/b/{budget.pk}/"
    assert b"Set up My budget" in page.content
    assert Client().get("/setup/").url == "/login/"


@pytest.mark.parametrize(
    ("address", "allowed"),
    [
        ("127.0.0.1", True),
        ("192.168.1.20", True),
        ("10.0.0.7", True),
        ("172.20.1.1", True),
        ("::1", True),
        ("::ffff:192.168.1.20", True),
        ("fe80::1%eth0", True),
        ("100.101.102.103", True),  # Tailscale
        ("fd7a:115c:a1e0::1", True),  # Tailscale over IPv6
        ("100.63.255.255", False),  # just outside Tailscale's range
        ("100.128.0.1", False),
        ("8.8.8.8", False),
        ("172.32.0.1", False),
        ("2001:db8::1", False),
        ("", False),
        ("not an ip", False),
    ],
)
def test_network_check(address, allowed, settings):
    assert is_allowed(address, parse_networks(settings.ALLOWED_NETWORKS)) is allowed


def test_tailscale_devices_can_connect_but_the_internet_cannot(client):
    assert client.get("/", REMOTE_ADDR="100.101.102.103").status_code == 200
    assert client.get("/", REMOTE_ADDR="8.8.8.8").status_code == 403


def test_requests_from_the_internet_are_refused(client):
    response = client.get("/", REMOTE_ADDR="8.8.8.8")
    assert response.status_code == 403
    assert b"only available on the local network" in response.content
    assert Client().get("/login/", REMOTE_ADDR="8.8.4.4").status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/accounts/",
        "/accounts/new/",
        "/expenses/",
        "/expenses/?group=account",
        "/expenses/new/",
        "/categories/",
        "/income/",
        "/income/new/",
        "/forecast/",
        "/forecast/?month=2025-09",
        "/forecast/?month=bad",
        "/history/",
        "/history/?by=expense&year=2025",
        "/history/?by=account&year=2025",
        "/settings/",
        "/users/",
        "/closes/",
        "/balance/",
        "/accounts/correct/nemkonto/",
    ],
)
def test_pages_render(client, budget, path):
    month_end(client, "2025-05")
    month_end(client, "2025-06", spending={"Rent": "10.000", "Groceries": "4.100"})
    response = client.get(path)
    assert response.status_code == 200


def test_expense_pages_render(client, budget):
    month_end(client, "2025-05")
    rent = Expense.objects.get(name="Rent")
    for path in (
        f"/expenses/{rent.id}/",
        f"/expenses/{rent.id}/edit/",
        f"/expenses/{rent.id}/end/",
    ):
        assert client.get(path).status_code == 200


def test_new_expenses_start_on_the_budget_account(client, budget, accounts):
    for path in ("/expenses/new/", "/start/expenses/"):
        form = client.get(path).context["form"]
        assert form["account"].value() == accounts["Budget"].id


def test_add_expense_with_danish_amounts(client, budget, accounts):
    response = client.post(
        "/expenses/new/",
        {
            "name": "Car insurance",
            "amount": "4.812,50",
            "interval_months": "12",
            "first_due": "2025-11-01",
            "kind": "fixed",
            "account": accounts["Budget"].id,
            "category": "",
            "starting_balance": "1.000",
            "end_date": "",
            "notes": "",
        },
    )
    assert response.status_code == 302
    car = Expense.objects.get(name="Car insurance")
    assert car.amount == 481250
    assert car.starting_balance == 100000
    assert car.category is None
    assert car.start_month == date(2025, 5, 1)  # counts from the coming month-end


def test_expense_added_later_starts_at_the_next_month_end(client, budget, accounts):
    month_end(client, "2025-05")
    client.post(
        "/expenses/new/",
        {
            "name": "Gym",
            "amount": "300",
            "interval_months": "1",
            "first_due": "2025-06-10",
            "kind": "fixed",
            "account": accounts["Budget"].id,
        },
    )
    assert Expense.objects.get(name="Gym").start_month == date(2025, 6, 1)


def test_expense_form_rejects_bad_input(client, budget, accounts):
    response = client.post(
        "/expenses/new/",
        {
            "name": "Broken",
            "amount": "-5",
            "interval_months": "1",
            "first_due": "2025-06-10",
            "end_date": "2025-01-01",
            "kind": "fixed",
            "account": accounts["NemKonto"].id,
        },
    )
    assert response.status_code == 200
    form = response.context["form"]
    assert set(form.errors) == {"amount", "account", "end_date"}


def test_drag_and_drop_moves_expenses(client, budget, accounts):
    rent = Expense.objects.get(name="Rent")
    insurance = Category.objects.get(name="Insurance")
    json = {"HTTP_ACCEPT": "application/json"}
    response = client.post(
        f"/expenses/{rent.id}/move/", {"field": "category", "value": insurance.id}, **json
    )
    assert response.json()["ok"]
    rent.refresh_from_db()
    assert rent.category == insurance

    client.post(f"/expenses/{rent.id}/move/", {"field": "category", "value": ""}, **json)
    rent.refresh_from_db()
    assert rent.category is None

    response = client.post(
        f"/expenses/{rent.id}/move/", {"field": "account", "value": accounts["Food"].id}, **json
    )
    assert response.json()["ok"]
    rent.refresh_from_db()
    assert rent.account == accounts["Food"]

    response = client.post(
        f"/expenses/{rent.id}/move/", {"field": "account", "value": accounts["NemKonto"].id}, **json
    )
    assert response.status_code == 400
    assert client.get(f"/expenses/{rent.id}/move/").status_code == 405


def test_moving_an_expense_with_money_warns_about_the_bank(client, budget, accounts):
    month_end(client, "2025-05")
    rent = Expense.objects.get(name="Rent")
    response = client.post(
        f"/expenses/{rent.id}/move/",
        {"field": "account", "value": accounts["Food"].id},
        HTTP_ACCEPT="application/json",
    )
    assert "Move its balance of 10.000,00 from Budget to Food" in response.json()["message"]


def test_expense_with_history_cannot_be_deleted(client, budget):
    month_end(client, "2025-05")
    rent = Expense.objects.get(name="Rent")
    client.post(f"/expenses/{rent.id}/delete/")
    assert Expense.objects.filter(pk=rent.pk).exists()
    response = client.post(f"/expenses/{rent.id}/end/", {"end_date": "2025-08-31"})
    assert response.status_code == 302
    rent.refresh_from_db()
    assert rent.end_date == date(2025, 8, 31)


def test_nemkonto_and_savings_account_are_protected(client, accounts):
    client.post(f"/accounts/{accounts['NemKonto'].id}/delete/")
    client.post(f"/accounts/{accounts['Savings'].id}/delete/")
    assert set(a.name for a in accounts.values()) == {"NemKonto", "Budget", "Food", "Savings"}
    assert all(type(a).objects.filter(pk=a.pk).exists() for a in accounts.values())


def test_general_savings_can_move_to_another_account(client, accounts):
    response = client.post(
        f"/accounts/{accounts['Budget'].id}/edit/",
        {"name": "Budget", "holds_general_savings": "on"},
    )
    assert response.status_code == 302
    accounts["Budget"].refresh_from_db()
    accounts["Savings"].refresh_from_db()
    assert accounts["Budget"].holds_general_savings
    assert not accounts["Savings"].holds_general_savings


def test_categories_can_be_added_reordered_and_deleted(client):
    client.post("/categories/", {"name": "Pets"})
    pets = Category.objects.get(name="Pets")
    before = list(Category.objects.values_list("name", flat=True))
    client.post(f"/categories/{pets.id}/move/up/")
    after = list(Category.objects.values_list("name", flat=True))
    assert after.index("Pets") == before.index("Pets") - 1
    client.post(f"/categories/{pets.id}/delete/")
    assert not Category.objects.filter(name="Pets").exists()


def test_people_can_be_added(client):
    response = client.post(
        "/users/",
        {
            "username": "sam",
            "first_name": "Sam",
            "password1": "correct horse battery",
            "password2": "correct horse battery",
        },
    )
    assert response.status_code == 302
    assert get_user_model().objects.filter(username="sam").exists()


def test_malformed_posts_do_not_crash(client, budget):
    month_end(client, "2025-05", close=False)
    response = client.post("/month-end/2025-05/transfers/", {"action": "tick", "account": "x"})
    assert response.status_code == 404
    client.post("/month-end/2025-05/close/")
    assert client.post("/closes/2025-05/", {"transfer": "nope"}).status_code == 404
    rent = Expense.objects.get(name="Rent")
    response = client.post(f"/expenses/{rent.id}/move/", {"field": "category", "value": "1; drop"})
    assert response.status_code == 400
    assert client.post("/categories/99999/move/up/").status_code == 404


def test_warning_when_expenses_exceed_income(client, budget, accounts):
    # Income 25.000; rent 10.000 + groceries 4.000 + holiday 30.000/12 = 16.500 a month.
    page = client.get("/expenses/new/")
    assert b"Room for 8.500 more a month" in page.content
    response = client.post(
        "/expenses/new/",
        {
            "name": "New car loan",
            "amount": "10.500",
            "interval_months": "1",
            "first_due": "2025-05-15",
            "kind": "fixed",
            "account": accounts["Budget"].id,
        },
        follow=True,
    )
    text = response.content.decode()
    assert "27.000,00 a month on average, 2.000,00 more than your expected income" in text
    # General Savings starts at 10.000: May to September, then it runs out.
    assert "covers 5 months and runs out in October 2025" in text
    assert "2.000,00 more than your expected income" in client.get("/").content.decode()


def test_no_warning_when_income_covers_expenses(client, budget):
    response = client.get("/", follow=True)
    assert "more than your expected income" not in response.content.decode()


def test_expenses_can_be_reordered_within_a_category(client, budget, accounts):
    house = Category.objects.get(name="House")
    rent = Expense.objects.get(name="Rent")
    water = Expense.objects.create(
        budget=budget,
        name="Water",
        amount=30000,
        first_due=date(2025, 5, 1),
        account=accounts["Budget"],
        category=house,
        sort_order=5,
    )
    json = {"HTTP_ACCEPT": "application/json"}
    response = client.post(
        f"/expenses/{water.id}/move/",
        {"field": "category", "value": house.id, "order": f"{water.id},{rent.id}"},
        **json,
    )
    assert response.json() == {"ok": True, "message": "Order saved."}
    assert list(house.expenses.values_list("name", flat=True)) == ["Water", "Rent"]
    board = client.get("/expenses/").content.decode()
    assert board.index(">Water<") < board.index(">Rent<")
    bad = client.post(
        f"/expenses/{water.id}/move/",
        {"field": "category", "value": house.id, "order": "x"},
        **json,
    )
    assert bad.status_code == 400


def test_board_totals_count_one_off_goals_like_the_month_end(client, budget, accounts):
    """The ≈/mo of a column is what its expenses take a month, one-off goals included."""
    Expense.objects.create(
        budget=budget,
        name="New car",
        amount=1000000,
        interval_months=0,
        first_due=date(2026, 2, 1),
        account=accounts["Savings"],
    )
    board = client.get("/expenses/?group=account")
    columns = {column["name"]: column["monthly"] for column in board.context["columns"]}
    # Holiday 30.000 a year is 2.500; the car 10.000 over May–February is 1.000.
    assert columns["Savings"] == 250000 + 100000
    first = services.forecast(budget, 1)[0].close
    contributions = {
        e.name: first.lines[e.id].contribution for e in accounts["Savings"].expenses.all()
    }
    # The month-end transfers the same for the car. Holiday has nothing saved yet, so until its
    # payment in March it catches up: 30.000 over 11 transfers, more than the average.
    assert contributions == {"New car": 100000, "Holiday": 272800}


def test_expense_cards_show_the_month_balance_and_next_payment(client, budget, user):
    """Each card: what it takes a month, the next payment and when, how much of it is there."""
    month_end(client, "2025-05")
    SpendingEntry.objects.create(
        expense=Expense.objects.get(name="Rent"), month=date(2025, 5, 1), amount=1100000
    )
    SpendingEntry.objects.create(
        expense=Expense.objects.get(name="Holiday"), month=date(2025, 5, 1), amount=100000
    )
    SpendingEntry.objects.create(
        expense=Expense.objects.get(name="Groceries"), month=date(2025, 5, 1), amount=100000
    )
    with freeze_time("2025-05-20"):
        page = client.get("/expenses/?group=account")
    cards = {
        card["expense"].name: card for column in page.context["columns"] for card in column["cards"]
    }
    rent, holiday, groceries = cards["Rent"], cards["Holiday"], cards["Groceries"]
    assert (rent["monthly"], rent["target"], rent["days"]) == (1000000, 1000000, 12)
    assert rent["status"] == ("bad", "below zero")  # 11.000 paid, 10.000 expected
    # Holiday saves 30.000 over 11 transfers; 1.000 was taken from it.
    assert (holiday["balance"], holiday["percent"]) == (172800, 6)
    assert holiday["status"] == ("warn", "short 1.000,00")
    assert (groceries["shape"], groceries["balance"], groceries["percent"]) == (
        "running",
        300000,
        75,
    )
    text = page.content.decode()
    assert "10.000 / month" in text
    assert 'Next <b class="num">10.000,00</b> on <b>1 Jun</b></span><span>in 12 days' in text
    assert "Spent through May</span><span>refilled 31 May" in text
    assert "left of 4.000" in text


def test_coming_up_is_only_short_when_the_month_ends_do_not_cover_it(client, budget, accounts):
    """Ready: the money is there. On track: the month-end before the due date brings it.
    Short: not even that is enough."""
    Expense.objects.create(
        budget=budget,
        name="Car service",
        amount=1200000,
        interval_months=12,
        first_due=date(2025, 6, 15),
        account=accounts["Budget"],
    )
    month_end(client, "2025-05")  # Rent 10.000 and the car service 6.000 (of 12.000) set aside
    rent = Expense.objects.get(name="Rent")
    SpendingEntry.objects.create(expense=rent, month=date(2025, 5, 1), amount=1000000)
    with freeze_time("2025-05-20"):
        rows = {row["expense"].name: row for row in client.get("/").context["upcoming"]}
    # Rent was paid on 1 May; the 31 May transfer brings the 10.000 for 1 June.
    assert (rows["Rent"]["balance"], rows["Rent"]["status"]) == (0, ("ok", "on track"))
    # The car service has half now and gets the other half on 31 May.
    assert rows["Car service"]["status"] == ("ok", "on track")

    # 1.000 of the car service money was used for something else: the month-end puts it back
    # from General Savings, since the car service is a fixed expense.
    car = Expense.objects.get(name="Car service")
    SpendingEntry.objects.create(expense=car, month=date(2025, 5, 1), amount=100000)
    with freeze_time("2025-05-20"):
        rows = {row["expense"].name: row for row in client.get("/").context["upcoming"]}
    assert rows["Car service"]["status"] == ("ok", "on track")

    # A variable expense is not put back: even the transfer is short.
    Expense.objects.filter(pk=car.pk).update(kind="variable")
    with freeze_time("2025-05-20"):
        page = client.get("/")
    rows = {row["expense"].name: row for row in page.context["upcoming"]}
    assert rows["Car service"]["status"] == ("warn", "short 1.000")
    assert rows["Car service"]["available"] == 1100000
    assert "<i>On track</i>: the month-end transfers before the due date" in page.content.decode()


def test_long_lists_fold_away(client, budget, accounts):
    """With many expenses: the board groups fold, an account lists its expenses folded, the
    overview shows the first ten payments and the month-end hides what is not due."""
    for number in range(12):
        Expense.objects.create(
            budget=budget,
            name=f"Bill {number:02}",
            amount=10000,
            interval_months=1,
            first_due=date(2025, 6, 10),
            account=accounts["Budget"],
        )
    board = client.get("/expenses/").content.decode()
    assert '<details class="column" open data-value=' in board
    assert "≈ <b>" in board and 'data-toggle-groups="#board"' in board

    page = client.get("/accounts/").content.decode()
    assert '<details class="expense-list" data-remember=' in page  # 13 on Budget: folded
    assert "13 expenses" in page
    assert '<details class="expense-list" open data-remember=' in page  # Food: 1, open
    assert 'class="item" href=' in page  # names are quiet links

    with freeze_time("2025-05-20"):
        response = client.get("/")
    upcoming = len(response.context["upcoming"])
    assert upcoming > 10
    assert f"Show {upcoming - 10} more" in response.content.decode()

    month_end(client, "2025-05")
    spending = client.get("/month-end/2025-06/spending/").content.decode()
    assert "12 more, not due in May" in spending  # the bills are due in June
    assert spending.index("Rent") < spending.index("12 more, not due in May")


def test_menu_groups_the_pages(client, budget):
    menu = client.get("/").content.decode()
    order = [menu.index(f">{name}") for name in ("Overview", "Month-end", "Balance")]
    order += [menu.index(f">{name}</a>") for name in ("Expenses", "Income", "Accounts")]
    order += [menu.index(f">{name}</a>") for name in ("Forecast", "History", "Settings")]
    assert order == sorted(order)
