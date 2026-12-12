"""The world's people directory: return dates from out-of-office text."""
from datetime import date

from app.runtime.people import return_date

REF = date(2026, 12, 12)


def test_return_date_follows_an_until_word():
    assert return_date("I am out of the office until 21 December 2026 without email access.", REF) == date(2026, 12, 21)
    assert return_date("Ich bin bis zum 4.1. nicht im Büro.", REF) == date(2027, 1, 4)
    assert return_date("Back on January 5th.", REF) == date(2027, 1, 5)
    assert return_date("Abwesend bis 7. Januar", REF) == date(2027, 1, 7)
    assert return_date("Je suis absent jusqu'au 2026-12-28.", REF) == date(2026, 12, 28)


def test_dates_in_the_quoted_subject_do_not_count():
    # an automatic reply repeats the subject it answers; its deadline is not a return date
    assert return_date("Automatic reply: Re: DECISION by Sat 12 Dec: PO 4500318932", REF) is None
    assert return_date("Out of office. Delivery planned for 14.01.2027.", REF) is None
