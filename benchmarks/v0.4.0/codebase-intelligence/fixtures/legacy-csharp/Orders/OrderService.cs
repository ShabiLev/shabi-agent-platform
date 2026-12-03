namespace Sample.Orders
{
    public class OrderService
    {
        private readonly OrderRepository _repo = new OrderRepository();

        public decimal ComputeTotal(int orderId)
        {
            var lines = _repo.LoadLines(orderId);
            decimal total = 0;
            foreach (var line in lines) { total += line.Price * line.Quantity; }
            return total;
        }
    }
}
