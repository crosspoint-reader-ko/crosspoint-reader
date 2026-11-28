"""Recheck the delivered clean-commit export and all raw observations against its generation receipt."""
from layout import read, require
from verify_archive import arguments, output, verify_all

if __name__=='__main__':
    parser=arguments()
    parser.add_argument('--receipt',help='sealed generation receipt (default ROOT/verified.json)')
    args=parser.parse_args()
    from pathlib import Path
    data=verify_all(args)
    require(data==read(Path(args.receipt) if args.receipt else args.root/'verified.json'),
            'committed archive differs from verified generation receipt')
    output(data,args.out)
