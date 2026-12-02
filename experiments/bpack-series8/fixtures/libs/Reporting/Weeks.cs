namespace Reporting;

public static class Weeks
{
    private static readonly System.DateTime[] Dates = {
        new(2015, 12, 31), new(2016, 1, 1), new(2018, 12, 31),
        new(2021, 1, 3), new(2021, 1, 4), new(2024, 12, 30)
    };

    public static long Sum(long n)
    {
        long sum = 0;
        for (long i = 0; i < n; i++)
        {
            var date = Dates[(int)((5 * i + 2) % Dates.Length)];
            sum += 100 * (System.Globalization.ISOWeek.GetYear(date) - 2000)
                 + System.Globalization.ISOWeek.GetWeekOfYear(date);
        }
        return sum;
    }
}
