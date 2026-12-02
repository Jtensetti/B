namespace CheckDigit;
public static class Check
{
    /// Sum the alternating weights of the low decimal digit of each serial number.
    public static long DigitTotal(long n)
    {
        long total = 0;
        for (long serial = 0; serial < n; serial++)
            total += (serial % 10) * ((serial / 10) % 2 == 0 ? 1 : 3);
        return total;
    }
}
