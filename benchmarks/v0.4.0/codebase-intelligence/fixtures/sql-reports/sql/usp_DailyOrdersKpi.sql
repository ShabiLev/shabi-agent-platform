-- Synthetic T-SQL fixture: no real schema, no real data.
CREATE PROCEDURE dbo.usp_DailyOrdersKpi @FromDate date, @ToDate date AS
BEGIN
    SET NOCOUNT ON;
    SELECT CAST(o.CreatedAt AS date) AS Day, COUNT(*) AS Orders, SUM(o.Total) AS Revenue
    FROM dbo.SampleOrders AS o
    WHERE o.CreatedAt >= @FromDate AND o.CreatedAt < DATEADD(day, 1, @ToDate) AND o.IsDeleted = 0
    GROUP BY CAST(o.CreatedAt AS date);
END
