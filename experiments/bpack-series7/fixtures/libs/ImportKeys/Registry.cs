namespace ImportKeys;

public static class Registry
{
    private static readonly string[] Keys = {
        "dc7ad1a7-71a1-463e-a365-1ff047ccb387",
        "DC7AD1A7-71A1-463E-A365-1FF047CCB387",
        "dc7ad1a771a1463ea3651ff047ccb387",
        "{dc7ad1a7-71a1-463e-a365-1ff047ccb387}",
        "00000000-0000-0000-0000-000000000000",
        "dc7ad1a7-71a1-463e-a365-1ff047ccz387"
    };

    public static long Accepted(long n)
    {
        long accepted = 0;
        for (long i = 0; i < n; i++)
        {
            int k = (int)((5 * i + 3) % Keys.Length);
            if (System.Guid.TryParseExact(Keys[k], "D", out _))
                accepted += k + 1;
        }
        return accepted;
    }
}
