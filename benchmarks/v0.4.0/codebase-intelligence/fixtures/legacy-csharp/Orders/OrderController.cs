namespace Sample.Orders
{
    public class OrderController
    {
        private readonly OrderService _service = new OrderService();

        public decimal GetOrderTotal(int orderId)
        {
            return _service.ComputeTotal(orderId);
        }
    }
}
