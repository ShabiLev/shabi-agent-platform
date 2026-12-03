-- Synthetic schema for the sql-reports fixture.
CREATE TABLE dbo.SampleOrders (Id int PRIMARY KEY, CreatedAt datetime2 NOT NULL, Total decimal(10,2) NOT NULL, IsDeleted bit NOT NULL DEFAULT 0);
