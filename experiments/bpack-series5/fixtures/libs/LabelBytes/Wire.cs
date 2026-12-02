namespace LabelBytes;

public static class Wire
{
    private static readonly string[] Labels = { "Å", "B", "📦", "東京", "é0" };

    public static long Size(long n)
    {
        long total = 0;
        for (long i = 0; i < n; i++)
            total += System.Text.Encoding.UTF8.GetByteCount(Labels[(int)((3 * i + 1) % 5)]);
        return total;
    }
}
