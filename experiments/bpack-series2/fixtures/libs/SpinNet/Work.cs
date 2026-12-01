namespace SpinNet;

public static class Work
{
    /// The sum of i mod 97 for 0 <= i < n.
    public static long Spin(long n)
    {
        long s = 0;
        for (long i = 0; i < n; i++) s += i % 97;
        return s;
    }
}
