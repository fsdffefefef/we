from web3 import Web3
from eth_utils import to_checksum_address
import time
from decimal import Decimal
from datetime import datetime

# 配置常量
WBTC_CONTRACT_ADDRESS = "0x4f5b54d4AF2568cefafA73bB062e5d734b55AA05"
R2WBTC_CONTRACT_ADDRESS = "0xdcb5c62eac28d1efc7132ad99f2bd81973041d14"
EXCHANGE_CONTRACT_ADDRESS = "0x23b2615d783e16f14b62efa125306c7c69b4941a"
CHAIN_ID = 11155111  # Sepolia测试网链ID
MIN_WBTC_BALANCE = 100  # 最小WBTC余额 (基于精度8)
MAX_RETRIES = 3
RETRY_DELAY = 5
BLOCK_EXPLORER_URL = "https://sepolia.etherscan.io/tx/"
DECIMALS = 8  # WBTC和R2WBTC的精度
MAX_UINT256 = 2 ** 256 - 1  # 最大授权额度

# 基于成功交易的Gas数据
SUCCESS_GAS_LIMIT = 82463
SUCCESS_GAS_USED = 76863

# WBTC合约ABI
WBTC_ABI = [
    {
        "constant": True,
        "inputs": [{"name": "_owner", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "balance", "type": "uint256"}],
        "type": "function"
    },
    {
        "constant": True,
        "inputs": [
            {"name": "_owner", "type": "address"},
            {"name": "_spender", "type": "address"}
        ],
        "name": "allowance",
        "outputs": [{"name": "remaining", "type": "uint256"}],
        "type": "function"
    },
    {
        "constant": False,
        "inputs": [
            {"name": "_spender", "type": "address"},
            {"name": "_value", "type": "uint256"}
        ],
        "name": "approve",
        "outputs": [{"name": "success", "type": "bool"}],
        "type": "function"
    }
]

# 兑换合约ABI (根据输入数据构建)
EXCHANGE_ABI = [
    {
        "name": "exchange",
        "type": "function",
        "inputs": [
            {"type": "address", "name": "tokenAddress"},
            {"type": "uint256", "name": "amount"}
        ]
    }
]


def execute_transaction(rpc_url, wallet_address, private_key, proxy_session=None, log_function=None, pending=False):
    """执行WBTC兑换R2WBTC交易（包含批准步骤）"""

    # 定义内部日志函数
    def log(msg, level="info"):
        """统一的日志记录函数"""
        color_map = {
            "error": "#FF0000",  # 红色
            "warning": "#FFA500",  # 橙色
            "success": "#00AA00",  # 绿色
            "info": "#1E90FF"  # 蓝色
        }
        current_time = datetime.now().strftime("%H:%M:%S")
        color = color_map.get(level, "#000000")
        html_msg = f'<span style="color: {color}; font-weight: bold;">[{current_time}]</span> <span style="color: {color};">{msg}</span>'

        if log_function:
            log_function(html_msg, level)
        else:
            print(f"[{level}] {msg}")

    def format_transaction_result(tx_hash, amount, r2_amount, gas_used=None, gas_price=None, status=True):
        """格式化交易结果输出（HTML格式）"""
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        full_tx_hash = tx_hash if tx_hash.startswith('0x') else f'0x{tx_hash}'
        explorer_link = f"{BLOCK_EXPLORER_URL}{full_tx_hash}"
        tx_fee = Decimal(gas_used * gas_price) / Decimal(10 ** 18) if gas_used and gas_price else Decimal(0)

        # 金额格式化
        amount_formatted = Decimal(amount) / Decimal(10 ** DECIMALS)
        r2_amount_formatted = Decimal(r2_amount) / Decimal(10 ** DECIMALS)

        # 确定状态颜色
        status_color = "#00AA00" if status else "#FF0000"
        status_text = "成功" if status else "失败"

        # HTML格式结果
        result = (
            f'<b>WBTC → R2WBTC 兑换 | {current_time} | '
            f'<span style="color: {status_color};">{status_text}</span></b><br>'
            f'兑换金额: {amount_formatted:.8f} WBTC | '
            f'获得R2WBTC: {r2_amount_formatted:.8f} R2WBTC<br>'
            f'Gas费用: {tx_fee:.8f} ETH | '
            f'浏览器: <a href="{explorer_link}" style="color: #1E90FF; text-decoration: none;">{full_tx_hash}</a>'
        )
        return result

    def get_wbtc_balance(web3, wallet_address):
        """查询WBTC余额"""
        contract = web3.eth.contract(
            address=to_checksum_address(WBTC_CONTRACT_ADDRESS),
            abi=WBTC_ABI
        )
        return contract.functions.balanceOf(to_checksum_address(wallet_address)).call()

    def get_allowance(web3, wallet_address, spender_address):
        """查询授权额度"""
        contract = web3.eth.contract(
            address=to_checksum_address(WBTC_CONTRACT_ADDRESS),
            abi=WBTC_ABI
        )
        return contract.functions.allowance(
            to_checksum_address(wallet_address),
            to_checksum_address(spender_address)
        ).call()

    def get_r2wbtc_balance(web3, wallet_address):
        """查询R2WBTC余额"""
        contract = web3.eth.contract(
            address=to_checksum_address(R2WBTC_CONTRACT_ADDRESS),
            abi=WBTC_ABI  # 使用相同的ABI，因为都是ERC20
        )
        return contract.functions.balanceOf(to_checksum_address(wallet_address)).call()

    def build_exchange_data(amount):
        """构建兑换函数交易数据"""
        # 函数选择器 (exchange函数的签名哈希前4字节)
        function_selector = "0xadc9772e"

        # 将WBTC地址转换为32字节十六进制
        wbtc_address = WBTC_CONTRACT_ADDRESS[2:].zfill(64).lower()

        # 将金额转换为32字节十六进制
        amount_hex = hex(amount)[2:].zfill(64).lower()

        return function_selector + wbtc_address + amount_hex

    def build_approve_data(spender_address, amount):
        """构建批准函数交易数据"""
        # 函数选择器 (approve函数的签名哈希前4字节)
        function_selector = "0x095ea7b3"

        # 将授权地址转换为32字节十六进制
        spender_hex = spender_address[2:].zfill(64).lower()

        # 将金额转换为32字节十六进制
        amount_hex = hex(amount)[2:].zfill(64).lower()

        return function_selector + spender_hex + amount_hex

    def get_dynamic_gas_price(web3):
        """获取动态调整的Gas价格"""
        try:
            # 获取当前Gas价格
            current_gas_price = web3.eth.gas_price

            # 获取历史区块的Gas价格作为参考
            latest_block = web3.eth.get_block('latest')
            base_fee = latest_block.get('baseFeePerGas', current_gas_price)

            # 计算优先级费用（小费）
            max_priority_fee = web3.eth.max_priority_fee

            # 动态调整：基础费用 + 优先级费用 + 20%缓冲
            adjusted_gas_price = int(max(base_fee * 1.2 + max_priority_fee, current_gas_price * 1.2))

            # 确保不低于最低Gas价格
            min_gas_price = web3.to_wei(1, 'gwei')
            return max(adjusted_gas_price, min_gas_price)
        except:
            # 回退方案：增加20%的当前Gas价格
            return int(web3.eth.gas_price * 1.2)

    def send_transaction(web3, tx, private_key, description, log_func, pending=False):
        """通用交易发送函数"""
        # 签名交易
        signed_tx = web3.eth.account.sign_transaction(tx, private_key)
        log_func(f"{description}交易已签名", "info")

        # 解决Web3.py版本兼容性问题
        if hasattr(signed_tx, 'rawTransaction'):
            raw_tx_data = signed_tx.rawTransaction
        elif hasattr(signed_tx, 'raw_transaction'):
            raw_tx_data = signed_tx.raw_transaction
        else:
            error_msg = "无法获取原始交易数据"
            log_func(error_msg, "error")
            return None, error_msg

        # 发送交易 (带重试机制)
        tx_hash = None
        tx_hash_hex = None
        for attempt in range(MAX_RETRIES):
            try:
                tx_hash = web3.eth.send_raw_transaction(raw_tx_data)
                tx_hash_hex = tx_hash.hex()
                if not tx_hash_hex.startswith('0x'):
                    tx_hash_hex = f'0x{tx_hash_hex}'
                log_func(f"{description}交易已发送: {tx_hash_hex}", "info")
                return tx_hash_hex, None
            except Exception as e:
                error_str = str(e).lower()
                if "insufficient funds" in error_str:
                    error_msg = "账户余额不足支付Gas费用"
                elif "nonce too low" in error_str:
                    error_msg = "Nonce值过低，请检查pending交易"
                elif "replacement transaction underpriced" in error_str:
                    error_msg = "替换交易Gas价格不足"
                else:
                    error_msg = f"交易广播失败: {str(e)}"

                if attempt == MAX_RETRIES - 1:
                    log_func(error_msg, "error")
                    return None, error_msg

                log_func(f"广播失败: {error_msg}, 第 {attempt + 1}/{MAX_RETRIES} 次重试...", "warning")
                time.sleep(RETRY_DELAY)

        return None, "交易发送失败"

    def wait_for_confirmation(web3, tx_hash, description, log_func):
        """等待交易确认"""
        log_func(f"等待{description}交易确认...", "info")
        start = time.time()
        receipt = None
        while time.time() - start < 120:
            try:
                receipt = web3.eth.get_transaction_receipt(tx_hash)
                if receipt:
                    break
            except:
                pass
            time.sleep(5)

        if receipt:
            return receipt
        else:
            log_func(f"{description}交易确认超时", "warning")
            return None

    try:
        # 初始化Web3
        web3 = Web3(Web3.HTTPProvider(
            rpc_url,
            session=proxy_session if proxy_session else None
        ))

        if not web3.is_connected():
            log("RPC连接失败", "error")
            return False, "RPC连接失败"

        # 账户验证
        account = web3.eth.account.from_key(private_key)
        if account.address.lower() != wallet_address.lower():
            log("私钥与地址不匹配", "error")
            return False, "私钥与地址不匹配"

        # 获取初始R2WBTC余额
        initial_r2wbtc_balance = get_r2wbtc_balance(web3, wallet_address)
        log(f"初始R2WBTC余额: {Decimal(initial_r2wbtc_balance) / Decimal(10 ** DECIMALS):.8f}", "info")

        # 检查WBTC余额
        wbtc_balance = get_wbtc_balance(web3, wallet_address)
        balance_formatted = Decimal(wbtc_balance) / Decimal(10 ** DECIMALS)
        log(f"当前WBTC余额: {balance_formatted:.8f} WBTC", "info")

        if wbtc_balance <= MIN_WBTC_BALANCE:
            error_msg = f"WBTC余额不足 (当前: {balance_formatted:.8f} WBTC)"
            log(error_msg, "error")
            return False, error_msg

        # 计算兑换金额(99%)
        exchange_amount = int(wbtc_balance * 0.99)
        if exchange_amount <= 0:
            error_msg = "兑换金额计算错误，金额为0"
            log(error_msg, "error")
            return False, error_msg

        # 检查授权额度
        current_allowance = get_allowance(web3, wallet_address, EXCHANGE_CONTRACT_ADDRESS)
        log(f"当前授权额度: {Decimal(current_allowance) / Decimal(10 ** DECIMALS):.8f} WBTC", "info")

        # 如果授权不足，先执行批准交易
        if current_allowance < exchange_amount:
            log("授权额度不足，需要执行批准交易", "warning")

            # 获取动态调整的Gas价格
            increased_gas_price = get_dynamic_gas_price(web3)
            gas_price_gwei = web3.from_wei(increased_gas_price, 'gwei')
            log(f"动态Gas价格: {gas_price_gwei:.6f} Gwei", "info")

            # 获取nonce
            nonce = web3.eth.get_transaction_count(wallet_address, 'pending')
            log(f"钱包Nonce: {nonce}", "info")

            # 构建批准交易数据
            data = build_approve_data(EXCHANGE_CONTRACT_ADDRESS, MAX_UINT256)

            # 估算Gas Limit
            try:
                # 使用合约函数估算
                contract = web3.eth.contract(
                    address=to_checksum_address(WBTC_CONTRACT_ADDRESS),
                    abi=WBTC_ABI
                )
                estimated_gas = contract.functions.approve(
                    to_checksum_address(EXCHANGE_CONTRACT_ADDRESS),
                    MAX_UINT256
                ).estimate_gas({
                    'from': wallet_address
                })
                gas_limit = int(estimated_gas * 1.3)  # 增加30%缓冲
                log(f"批准交易Gas估算: {estimated_gas} + 30%缓冲 = {gas_limit}", "info")
            except Exception as e:
                # 回退到历史数据
                gas_limit = 50000
                log(f"使用默认Gas Limit: {gas_limit}", "warning")

            # 构建批准交易
            approve_tx = {
                'type': 2,
                'chainId': CHAIN_ID,
                'to': to_checksum_address(WBTC_CONTRACT_ADDRESS),
                'value': 0,
                'nonce': nonce,
                'gas': gas_limit,
                'maxPriorityFeePerGas': int(increased_gas_price * 0.8),
                'maxFeePerGas': increased_gas_price,
                'data': data
            }

            # 发送批准交易
            tx_hash_hex, error = send_transaction(
                web3,
                approve_tx,
                private_key,
                "批准",
                log,
                pending
            )

            if error:
                log(f"批准交易失败: {error}", "error")
                return False, f"批准交易失败: {error}"

            # 如果pending模式，直接返回
            if pending:
                log("批准交易已发送 (等待确认)", "info")
                return True, "批准交易已发送 (等待确认)"

            # 等待批准交易确认
            receipt = wait_for_confirmation(web3, tx_hash_hex, "批准", log)
            if not receipt or receipt.status != 1:
                log("批准交易失败", "error")
                return False, "批准交易失败"

            log("批准交易成功完成", "success")

            # 更新nonce
            nonce += 1
        else:
            nonce = web3.eth.get_transaction_count(wallet_address, 'pending')
            log(f"授权额度足够，直接进行兑换", "success")

        # 开始兑换交易
        log(f"准备兑换: {Decimal(exchange_amount) / Decimal(10 ** DECIMALS):.8f} WBTC → R2WBTC", "info")

        # 获取动态调整的Gas价格（可能已过时，重新获取）
        increased_gas_price = get_dynamic_gas_price(web3)
        gas_price_gwei = web3.from_wei(increased_gas_price, 'gwei')
        log(f"动态Gas价格: {gas_price_gwei:.6f} Gwei", "info")

        # 构建兑换交易数据
        data = build_exchange_data(exchange_amount)

        # 改进的Gas Limit估算
        try:
            # 方法1: 使用合约函数估算
            contract = web3.eth.contract(
                address=to_checksum_address(EXCHANGE_CONTRACT_ADDRESS),
                abi=EXCHANGE_ABI
            )
            estimated_gas = contract.functions.exchange(
                to_checksum_address(WBTC_CONTRACT_ADDRESS),
                exchange_amount
            ).estimate_gas({
                'from': wallet_address
            })
            gas_limit = int(estimated_gas * 1.3)  # 增加30%缓冲
            log(f"Gas估算成功: {estimated_gas} + 30%缓冲 = {gas_limit}", "info")
        except Exception as e:
            # 方法2: 使用通用交易估算
            try:
                estimated_gas = web3.eth.estimate_gas({
                    'from': wallet_address,
                    'to': to_checksum_address(EXCHANGE_CONTRACT_ADDRESS),
                    'data': data
                })
                gas_limit = int(estimated_gas * 1.3)
                log(f"备用Gas估算: {estimated_gas} + 30%缓冲 = {gas_limit}", "warning")
            except:
                # 方法3: 基于历史成功交易的Gas Limit
                gas_limit = int(SUCCESS_GAS_LIMIT * 1.3)
                log(f"使用历史Gas Limit: {SUCCESS_GAS_LIMIT} + 30%缓冲 = {gas_limit}", "warning")

        # 构建兑换交易
        exchange_tx = {
            'type': 2,
            'chainId': CHAIN_ID,
            'to': to_checksum_address(EXCHANGE_CONTRACT_ADDRESS),
            'value': 0,
            'nonce': nonce,
            'gas': gas_limit,
            'maxPriorityFeePerGas': int(increased_gas_price * 0.8),
            'maxFeePerGas': increased_gas_price,
            'data': data
        }

        # 发送兑换交易
        tx_hash_hex, error = send_transaction(
            web3,
            exchange_tx,
            private_key,
            "兑换",
            log,
            pending
        )

        if error:
            log(f"兑换交易失败: {error}", "error")
            return False, f"兑换交易失败: {error}"

        # 如果pending模式，直接返回
        if pending:
            result = (
                f'<b>WBTC → R2WBTC 兑换 | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} | '
                f'<span style="color: #00AA00;">已发送</span></b><br>'
                f'兑换金额: {Decimal(exchange_amount) / Decimal(10 ** DECIMALS):.8f} WBTC<br>'
                f'浏览器: <a href="{BLOCK_EXPLORER_URL}{tx_hash_hex}" style="color: #1E90FF; text-decoration: none;">{tx_hash_hex}</a>'
            )
            log("兑换交易已发送 (等待确认)", "info")
            log(result, "success")
            return True, "兑换交易已发送 (等待确认)"

        # 等待兑换交易确认
        receipt = wait_for_confirmation(web3, tx_hash_hex, "兑换", log)
        if not receipt:
            # 超时处理
            final_r2wbtc_balance = get_r2wbtc_balance(web3, wallet_address)
            r2_amount_received = final_r2wbtc_balance - initial_r2wbtc_balance
            result = (
                f'<b>WBTC → R2WBTC 兑换 | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} | '
                f'<span style="color: #FFA500;">超时</span></b><br>'
                f'兑换金额: {Decimal(exchange_amount) / Decimal(10 ** DECIMALS):.8f} WBTC | '
                f'获得R2WBTC: {Decimal(r2_amount_received) / Decimal(10 ** DECIMALS):.8f} R2WBTC<br>'
                f'浏览器: <a href="{BLOCK_EXPLORER_URL}{tx_hash_hex}" style="color: #1E90FF; text-decoration: none;">{tx_hash_hex}</a>'
            )
            log("交易确认超时", "warning")
            log(result, "warning")
            return False, "交易确认超时"

        # 处理交易结果
        gas_used = receipt.gasUsed
        gas_price = receipt.effectiveGasPrice
        final_r2wbtc_balance = get_r2wbtc_balance(web3, wallet_address)
        r2_amount_received = final_r2wbtc_balance - initial_r2wbtc_balance

        if receipt.status == 1:
            result = (
                f'<b>WBTC → R2WBTC 兑换 | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} | '
                f'<span style="color: #00AA00;">成功</span></b><br>'
                f'兑换金额: {Decimal(exchange_amount) / Decimal(10 ** DECIMALS):.8f} WBTC | '
                f'获得R2WBTC: {Decimal(r2_amount_received) / Decimal(10 ** DECIMALS):.8f} R2WBTC<br>'
                f'Gas费用: {Decimal(gas_used * gas_price) / Decimal(10 ** 18):.8f} ETH | '
                f'浏览器: <a href="{BLOCK_EXPLORER_URL}{tx_hash_hex}" style="color: #1E90FF; text-decoration: none;">{tx_hash_hex}</a>'
            )
            log("兑换交易成功", "success")
            log(result, "success")
            return True, "兑换交易成功"
        else:
            result = (
                f'<b>WBTC → R2WBTC 兑换 | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} | '
                f'<span style="color: #FF0000;">失败</span></b><br>'
                f'兑换金额: {Decimal(exchange_amount) / Decimal(10 ** DECIMALS):.8f} WBTC<br>'
                f'Gas费用: {Decimal(gas_used * gas_price) / Decimal(10 ** 18):.8f} ETH | '
                f'浏览器: <a href="{BLOCK_EXPLORER_URL}{tx_hash_hex}" style="color: #1E90FF; text-decoration: none;">{tx_hash_hex}</a>'
            )
            log("兑换交易失败", "error")
            log(result, "error")
            return False, "兑换交易失败"

    except Exception as e:
        error_msg = f"交易失败: {type(e).__name__}: {str(e)}"
        log(error_msg, "error")
        return False, error_msg