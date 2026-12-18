import React from 'react';
import ReactDOM from 'react-dom';
import Modal from '../liveblog-common/components/modal/modal';
import CloseBtn from '../liveblog-common/components/modal/buttons/close';
import withModalContext from '../liveblog-common/components/modal/withContext';
import { apiGet, ApiError } from '../liveblog-common/api';
import { t, getLanguage, toLocale } from '../liveblog-common/i18n';
import { startCheckout, onPageRestore } from './checkout';

interface IPlan {
    priceId: string;
    productName: string;
    interval: 'month' | 'year';
    unitAmount: number;
    currency: string;
}

interface IProduct {
    name: string;
    plans: IPlan[];
}

interface IState {
    products: IProduct[] | null;
    error: string | null;
    pendingPriceId: string | null;
}

const groupByProduct = (plans: IPlan[]): IProduct[] => {
    const products: IProduct[] = [];

    plans.forEach((plan) => {
        let product = products.find((item) => item.name === plan.productName);

        if (!product) {
            product = { name: plan.productName, plans: [] };
            products.push(product);
        }
        product.plans.push(plan);
    });

    return products;
};

// Stripe's zero- and three-decimal currencies (https://docs.stripe.com/currencies).
// ISK and UGX are left out on purpose: Stripe still sends them with two decimals.
const ZERO_DECIMAL_CURRENCIES = [
    'bif', 'clp', 'djf', 'gnf', 'jpy', 'kmf', 'krw', 'mga',
    'pyg', 'rwf', 'vnd', 'vuv', 'xaf', 'xof', 'xpf',
];
const THREE_DECIMAL_CURRENCIES = ['bhd', 'jod', 'kwd', 'omr', 'tnd'];

const minorUnitsPerUnit = (currency: string): number => {
    if (ZERO_DECIMAL_CURRENCIES.includes(currency)) {
        return 1;
    }
    return THREE_DECIMAL_CURRENCIES.includes(currency) ? 1000 : 100;
};

const formatAmount = (plan: IPlan): string => {
    const currency = plan.currency.toLowerCase();
    const amount = new Intl.NumberFormat(toLocale(getLanguage()), {
        style: 'currency',
        currency: currency.toUpperCase(),
    }).format(plan.unitAmount / minorUnitsPerUnit(currency));

    // eslint-disable-next-line spaced-comment
    /// {{amount}} is a price with its currency, such as "€9.00".
    return plan.interval === 'year' ? t('{{amount}} per year', { amount }) : t('{{amount}} per month', { amount });
};

/** Lists the Solo and Team prices and opens Checkout for the one picked. */
class PlanPicker extends React.Component<{}, IState> {
    state: IState = { products: null, error: null, pendingPriceId: null };

    private stopListeningForRestore: () => void;

    componentDidMount() {
        this.stopListeningForRestore = onPageRestore(() => this.setState({ pendingPriceId: null }));
        apiGet('/billing/plans')
            .then((data) => {
                const plans: IPlan[] = ((data && data.plans) || []).map((plan) => ({
                    priceId: plan.price_id,
                    productName: plan.product_name,
                    interval: plan.interval,
                    unitAmount: plan.unit_amount,
                    currency: plan.currency,
                }));

                this.setState({ products: groupByProduct(plans) });
            })
            .catch((error) => {
                const fallbackMessage = t('Unable to load plans. Please try again later.');

                this.setState({
                    products: [],
                    error: error instanceof ApiError ? error.message : fallbackMessage,
                });
            });
    }

    componentWillUnmount() {
        this.stopListeningForRestore();
    }

    private choose(plan: IPlan) {
        this.setState({ pendingPriceId: plan.priceId, error: null });
        startCheckout(plan.priceId, t('Unable to start checkout. Please try again or contact support.'))
            .catch((error: Error) => {
                this.setState({ pendingPriceId: null, error: error.message });
            });
    }

    private renderBody() {
        const { products, error, pendingPriceId } = this.state;

        if (products === null) {
            return <p>{t('Loading plans...')}</p>;
        }

        return (
            <div className="plan-picker">
                {error && <p className="plan-picker__error" role="alert">{error}</p>}
                {products.length === 0 && !error && (
                    <p>{t('No plans are available right now. Please contact support.')}</p>
                )}
                {products.map((product) => (
                    <section className="plan-picker__product" aria-label={product.name} key={product.name}>
                        <h4 className="plan-picker__name">{product.name}</h4>
                        <div className="plan-picker__prices">
                            {product.plans.map((plan) => (
                                <button
                                    key={plan.priceId}
                                    className="btn btn--primary"
                                    data-price-id={plan.priceId}
                                    disabled={pendingPriceId !== null}
                                    onClick={() => this.choose(plan)}
                                    type="button"
                                >
                                    {formatAmount(plan)}
                                </button>
                            ))}
                        </div>
                    </section>
                ))}
            </div>
        );
    }

    render() {
        return (
            <Modal
                title={t('Choose a plan')}
                modalClass="plan-picker-modal"
                body={this.renderBody()}
                footer={<CloseBtn />}
            />
        );
    }
}

const PlanPickerModal = withModalContext<{}>(PlanPicker);
let mountPoint: HTMLElement | null = null;

/** Opens the plan picker, loading the plans afresh each time. */
export const openPlanPicker = (): void => {
    if (mountPoint) {
        ReactDOM.unmountComponentAtNode(mountPoint);
    } else {
        // A modal rendered inside the billing banner would sit under the
        // Bootstrap backdrop, so it gets its own node on body.
        mountPoint = document.createElement('div');
        document.body.appendChild(mountPoint);
    }

    const instance = ReactDOM.render(<PlanPickerModal />, mountPoint) as any;

    instance.openModal();
};
