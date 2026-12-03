using System.Collections.Generic;

namespace Sample.Orders
{
    public class OrderLine { public decimal Price; public int Quantity; }

    public class OrderRepository
    {
        public IList<OrderLine> LoadLines(int orderId)
        {
            return new List<OrderLine> { new OrderLine { Price = 2.5m, Quantity = 4 } };
        }
    }
}
