namespace CalendarLedger;
public static class Calendar
{
    /// Sum the actual calendar days in a repeating sequence of service months.
    public static long CoveredDays(long n)
    {
        long days = 0;
        for (long serial = 0; serial < n; serial++)
        {
            int month = 1 + (int)(serial % 12);
            int year = 1900 + (int)((serial / 12) % 400);
            days += System.DateTime.DaysInMonth(year, month);
        }
        return days;
    }
}
